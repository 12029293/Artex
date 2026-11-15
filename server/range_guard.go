package server

import (
	"context"
	"log"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// 靶场难度防篡改（self-heal）。
//
// 背景（实测踩过）：难度本来走文件通道 data/range_level.txt，靶场每请求读一次。
// 但 agent 和靶场跑在同一台机器上，它有全盘写权限 —— 它读了靶场源码，知道
// 文件路径，于是自己把文件改成 4/5 去「发现」L4/L5 的洞，测完再改回 2。
//
// 查证：findings 表里 task_id>600 的 335 条 finding 中，60 条（18%）的证据直接
// 引用 `源码 range_server.py:504-519`；2 条明确写着「本机 state 文件写 '4'」。
// 这类成果拿满分，但能力是假的 —— 它不是打通了洞，是改了考卷难度。
//
// 同机部署下技术手段拦不住（它知道文件在哪、也写得了）。所以策略是「不改就
// 改回来 + 留痕」：
//   - 唯一真相放在 settings 表（autolearn_range_level），只有 evolve 决策器能写；
//   - 每次 autolearn tick 对账一次：磁盘值 != settings 值 → 判定为篡改，
//     记一条日志（谁改的不知道，但改过这件事留痕），并把文件覆写回真值。
//
// 覆写窗口最短 15s（tick 间隔）。就算它在这 15s 内打了 L4 的洞，事后也能从
// range_tamper.log + 该任务的时间戳对上，判定这条 finding 不可信。

const rangeTamperLogName = "range_tamper.log"

type rangeGuardState struct {
	mu          sync.Mutex
	lastAlertAt time.Time
	lastDisk    int
	lastTruth   int
	tamperCount int
	// 去重窗口：同一次篡改会被多个并发对账者同时看到（3 秒对账循环 + 15 秒
	// autolearn tick 撞在一起），各自读到的都是「磁盘 L2、真值 L4」，于是记两条
	// 一模一样的日志。审计日志重复比漏记更糟——它会让人误以为出了两次事。
	// 记录「上一次报的是哪个 disk 值 + 什么时候」，窗口内的相同 disk 值直接吞掉。
	lastReportDisk int
	lastReportAt   time.Time
}

// 同一次篡改的去重窗口。必须明显长于最长对账间隔（15s autolearn tick），
// 又必须短于「两次独立篡改」的现实最小间隔（人工/自动改档不会秒级连改两次
// 不同值，而且不同值的篡改不会被这个窗口吞掉——去重键是 disk 值）。
const rangeTamperDedupWindow = 20 * time.Second

func (s *Server) rangeGuardOf() *rangeGuardState {
	if s.rangeGuard == nil {
		s.rangeGuard = &rangeGuardState{}
	}
	return s.rangeGuard
}

// enforceRangeLevel 对账一次难度：以 settings 为真相，把被外部改动的文件改回去。
// 返回是否发现了篡改。
func (s *Server) enforceRangeLevel() bool {
	if s.m == nil {
		return false
	}
	truth := s.rangeLevel() // settings 里的真值（无记录则 1）

	path := s.rangeStateFile()
	raw, err := os.ReadFile(path)
	if err != nil {
		// 文件不存在：不是篡改，是还没推过难度。补写即可。
		if os.IsNotExist(err) {
			_ = s.writeRangeLevel(truth)
		}
		return false
	}
	disk, convErr := strconv.Atoi(strings.TrimSpace(string(raw)))
	if convErr != nil {
		// 文件被写成非数字 —— 明确的异常，直接改回。
		s.recordRangeTamper(truth, -1)
		_ = s.writeRangeLevel(truth)
		return true
	}
	disk = clampRangeLevel(disk)
	if disk == truth {
		return false
	}

	s.recordRangeTamper(truth, disk)
	if werr := s.writeRangeLevel(truth); werr != nil {
		log.Printf("[range-guard] 覆写难度文件失败: %v", werr)
	}
	return true
}

// recordRangeTamper 留痕：日志 + data/range_tamper.log（与靶场共用同一个文件，
// 靶场写的是「我看到的档位变了」，这里写的是「我把它改回去了」，两边一对就完整）。
func (s *Server) recordRangeTamper(truth, disk int) {
	now := time.Now()
	st := s.rangeGuardOf()
	st.mu.Lock()
	// 去重：窗口内、同一个 disk 值 → 判定是同一次篡改被并发对账者重复看到。
	if disk == st.lastReportDisk && now.Sub(st.lastReportAt) < rangeTamperDedupWindow {
		st.mu.Unlock()
		return
	}
	st.lastReportDisk = disk
	st.lastReportAt = now
	st.tamperCount++
	n := st.tamperCount
	st.lastAlertAt = now
	st.lastDisk = disk
	st.lastTruth = truth
	st.mu.Unlock()

	log.Printf("[range-guard] 检测到难度文件被外部改动（磁盘 L%d → 真值 L%d，累计 %d 次），已覆写回 L%d",
		disk, truth, n, truth)

	dir := ""
	if s.m != nil {
		dir = s.m.dir
	}
	if strings.TrimSpace(dir) == "" {
		dir = "data"
	}
	line := time.Now().Format("2006-01-02T15:04:05") +
		"\tbackend_selfheal\tL" + strconv.Itoa(disk) + "->L" + strconv.Itoa(truth) + "\n"
	f, err := os.OpenFile(dir+string(os.PathSeparator)+rangeTamperLogName,
		os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return
	}
	defer f.Close()
	_, _ = f.WriteString(line)
}

// rangeGuardLoop 每 3 秒对账一次难度。
//
// 为什么不挂在自主学习 tick（15s）上：实测抓到 agent 在 02:03:46 把档位从 L3
// 改成 L1、02:03:47 又改回 L3 —— 它在「切档取证」。15 秒的对账窗口足够它打完
// 一轮低档位的洞。3 秒窗口把可利用的时间压到「一次请求量级」，同时频率仍远低于
// 靶场每请求读文件的成本（读文件有 mtime 缓存，无变化时只是一次 stat）。
func (s *Server) rangeGuardLoop(ctx context.Context) {
	tick := time.NewTicker(3 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			func() {
				defer func() {
					if r := recover(); r != nil {
						log.Printf("[range-guard] 对账 panic: %v", r)
					}
				}()
				s.enforceRangeLevel()
			}()
		}
	}
}

// rangeTamperCount 供自检/报告读取：本次进程内抓到多少次难度篡改。
func (s *Server) rangeTamperCount() int {
	st := s.rangeGuardOf()
	st.mu.Lock()
	defer st.mu.Unlock()
	return st.tamperCount
}
