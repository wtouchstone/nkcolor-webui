nkcolor Windows x86-64 test build

1. Extract the complete ZIP.
2. Keep the runtime and bin folders beside nkcolor-server.exe.
3. Change the scanner to the generic WinUSB driver.
4. Double-click nkcolor-server.exe.
5. On the first launch, answer the question in the console: type y or n,
   then press Enter.
6. Keep the console window open.
7. Open the address shown in the console if the browser does not open.

Server output and crash details are stored at:
%USERPROFILE%\Pictures\nkcolor\logs\nkcolor-server.log

The Nikon USB driver cannot be active while nkscan uses the scanner.

The Dust removal selector offers nkscan and Off. The active driver requests an
infrared scan automatically. The dust-removal implementation is built into nkscan.

This test build was cross-compiled. Windows SmartScreen can warn because the
executable has no code signature. The final release must use the native Windows
build script and must be tested on Windows.

Use File > Open Folder to open a scan project. Set Scan folder before a scan.
If Scan folder is empty, nkcolor uses a Windows temporary folder.
