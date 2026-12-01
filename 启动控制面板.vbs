' MultiHeads - E-ink notification control panel launcher (no console window)
' Pure ASCII content to avoid GBK/UTF-8 encoding issues on Chinese Windows
On Error Resume Next
Set WshShell = CreateObject("WScript.Shell")
pyExe = "D:\python\pythonw.exe"
script = "C:\Users\hp\WorkBuddy\2026-12-01-19-08-13\discord-epd\control_panel.pyw"

Set fso = CreateObject("Scripting.FileSystemObject")
If Not fso.FileExists(pyExe) Then
    MsgBox "Python not found: " & pyExe, 16, "MultiHeads - Launch failed"
    WScript.Quit
End If
If Not fso.FileExists(script) Then
    MsgBox "MultiHeads panel not found: " & script, 16, "MultiHeads - Launch failed"
    WScript.Quit
End If

WshShell.Run """" & pyExe & """ """ & script & """", 0, False
If Err.Number <> 0 Then
    MsgBox "Launch error: " & Err.Description, 16, "MultiHeads - Launch failed"
End If
Set WshShell = Nothing
Set fso = Nothing
