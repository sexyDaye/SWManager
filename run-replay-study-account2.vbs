' 2026-12-02: run run-replay-study-account2.bat with no console window (user: do not open several cmd windows on restart).
' Launch with: explorer.exe "<project>\run-replay-study-account2.vbs" so explorer is the parent (survives Claude app updates).
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c ""run-replay-study-account2.bat"" < nul", 0, False
