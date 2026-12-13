# Build and verify Team Mock Neck

[proxy.cpp](uniform_modding/team_mock_neck/proxy.cpp) forwards DirectInput and initializes the [collar draw hook](uniform_modding/team_mock_neck/bake.inc) and [player toggle](uniform_modding/team_mock_neck/player.inc). The [installer](uniform_modding/team_mock_neck/install.py) uses assets from the local SMB4 installation.

Compile from this folder with Python 3.11 or newer and MinGW-w64 GCC 13.1.0 (MSYS2 Rev6).

~~~powershell
python -B -m uniform_modding.team_mock_neck.proxy
Get-FileHash ./uniform_modding/team_mock_neck/team-runtime.dll -Algorithm SHA256
~~~

Expected DLL SHA-256

~~~text
00381a87337d1188cdc0f850b7c4391672bfa277183b50ff872766b915bbabf1
~~~

A different compiler or linker may produce different bytes. [SHA256SUMS.txt](SHA256SUMS.txt) covers the supplied files. Rebuild in a fresh extraction to retain the supplied DLL separately.

The bundled runtime's upstream sources are [CPython 3.11.4](https://github.com/python/cpython/tree/v3.11.4), [Tcl/Tk](https://www.tcl-lang.org/), and [Pillow](https://github.com/python-pillow/Pillow).
