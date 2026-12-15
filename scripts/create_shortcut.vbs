Set oWS = CreateObject("WScript.Shell")
sDesktop = oWS.SpecialFolders("Desktop")
Set oFS = CreateObject("Scripting.FileSystemObject")
sCurDir = oFS.GetParentFolderName(oFS.GetParentFolderName(WScript.ScriptFullName))
sLinkFile = sDesktop & "\PHARMAKON Studio Console.lnk"
Set oLink = oWS.CreateShortcut(sLinkFile)
oLink.TargetPath = sCurDir & "\Start_Pharmakon.bat"
oLink.WorkingDirectory = sCurDir
oLink.IconLocation = sCurDir & "\pharmakon_hd_256.ico,0"
oLink.Description = "PHARMAKON Studio Console // Neural Audio Antidote by Lex Gerek"
oLink.Save
