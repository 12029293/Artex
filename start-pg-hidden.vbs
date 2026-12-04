Option Explicit
Dim shell, fso, cmd, root
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "cmd.exe /c """"" & root & "\pg\pg_start.cmd"""""
shell.Run cmd, 0, False
