// dbq 是一个一次性诊断工具：直连 PG 打印关键沉淀数据。
package main

import (
	"database/sql"
	"fmt"
	"os"
	"strings"

	_ "github.com/lib/pq"
)

func main() {
	// 连接串从环境变量读取，避免把口令写进源码。
	// 例：export DBQ_DSN='host=127.0.0.1 port=5432 user=artex password=*** dbname=artex sslmode=disable'
	dsn := os.Getenv("DBQ_DSN")
	if dsn == "" {
		fmt.Println("DBQ_DSN 未设置，例：DBQ_DSN='host=127.0.0.1 port=5432 user=artex password=*** dbname=artex sslmode=disable'")
		os.Exit(1)
	}
	db, err := sql.Open("postgres", dsn)
	if err != nil {
		fmt.Println("open err:", err)
		os.Exit(1)
	}
	defer db.Close()
	queries := os.Args[1:]
	if len(queries) == 0 {
		queries = []string{
			`SELECT skill, found, count(*) FROM skill_usage GROUP BY skill, found ORDER BY 3 DESC LIMIT 20`,
		}
	}
	for _, q := range queries {
		fmt.Println("=== " + q + " ===")
		rows, err := db.Query(q)
		if err != nil {
			fmt.Println("query err:", err)
			continue
		}
		cols, _ := rows.Columns()
		fmt.Println(strings.Join(cols, " | "))
		for rows.Next() {
			vals := make([]any, len(cols))
			ptrs := make([]any, len(cols))
			for i := range vals {
				ptrs[i] = &vals[i]
			}
			if err := rows.Scan(ptrs...); err != nil {
				continue
			}
			parts := make([]string, len(cols))
			for i, v := range vals {
				switch t := v.(type) {
				case nil:
					parts[i] = "<nil>"
				case []byte:
					parts[i] = string(t)
				default:
					parts[i] = fmt.Sprint(t)
				}
			}
			fmt.Println(strings.Join(parts, " | "))
		}
		rows.Close()
	}
}
