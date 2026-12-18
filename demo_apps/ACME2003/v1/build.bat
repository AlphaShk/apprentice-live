@echo off
rem Rebuilds AcmeBM2003.exe with the C# compiler that ships with Windows (.NET Framework 4.x).
rem Nothing to install. Run from the folder that contains this file.
setlocal
set "CSC="
for %%F in (Framework64 FrameworkArm64 Framework) do (
  if exist "%WINDIR%\Microsoft.NET\%%F\v4.0.30319\csc.exe" if not defined CSC set "CSC=%WINDIR%\Microsoft.NET\%%F\v4.0.30319\csc.exe"
)
if not defined CSC (
  echo Could not find csc.exe under %WINDIR%\Microsoft.NET. Is .NET Framework 4.x enabled?
  exit /b 1
)
echo Using %CSC%
"%CSC%" /nologo /target:winexe /platform:anycpu /out:"%~dp0AcmeBM2003.exe" /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Xml.dll "%~dp0src\AcmeBM2003.cs"
if errorlevel 1 (
  echo Build FAILED.
  exit /b 1
)
echo Built AcmeBM2003.exe
