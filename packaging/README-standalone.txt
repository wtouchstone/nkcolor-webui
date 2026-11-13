nkcolor server

macOS:
Double-click "Start nkcolor.command".
Or run: ./start-nkcolor.sh

Windows:
Double-click "nkcolor-server\\nkcolor-server.exe".
For the cross-built test ZIP, double-click "nkcolor-server.exe" at the ZIP root.
Extract the complete ZIP first. Keep the runtime and bin folders beside the EXE.
The scanner must use the generic WinUSB driver. The Nikon driver cannot be active.

The Windows package uses the dust-removal implementation built into nkscan.
Its source archive and GPL-3.0 license are in the licenses folder.

The console shows the address to open on this machine and on the local network.
On the first launch, the console asks if nkcolor opens your default browser
each time the server starts. Type y or n, then press Enter. To see the question
again, delete browser-choice.json in the data folder. The server continues
without a browser on a headless machine.

Use File > Open Folder to open a scan project. Set Scan folder before a scan.
If Scan folder is empty, nkcolor uses an operating-system temporary folder.
Run the executable with --help to see all options.
