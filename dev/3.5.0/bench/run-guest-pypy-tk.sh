#!/bin/sh
set -eu
mkdir -p /tmp/p0
cd /tmp/p0
export PYTHONHASHSEED=350 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
python3 -m zipfile -e /mnt/in/p0.zip .
Xvfb :83 -screen 0 1280x860x24 >/tmp/x.log 2>&1 &
export DISPLAY=:83
sleep 1
pp=/root/pyemuera-review05/pypy/pypy3.12-v8.1.1-linux64/bin/pypy3.12
mkdir linux-pp-tk
cp -a "$(dirname "$(dirname "$pp")")" /tmp/pp
for lib in libtk8.6.so libtcl8.6.so; do
 ln -sf /usr/lib/$lib "/tmp/pp/lib/$lib"
done
for dir in tcl8.6 tk8.6; do
 mv "/tmp/pp/lib/$dir" "/tmp/pp/lib/$dir.orig"
 ln -s "/usr/lib/$dir" "/tmp/pp/lib/$dir"
done
pp=/tmp/pp/bin/pypy3.12
find /usr -name init.tcl -o -name tk.tcl
export TCL_LIBRARY=$(dirname "$(find /usr -name init.tcl | head -n1)")
export TK_LIBRARY=$(dirname "$(find /usr -name tk.tcl | head -n1)")
"$pp" -B -c 'import tkinter; t=tkinter.Tk(); print(t.tk.call("info","patchlevel"));t.destroy()'
"$pp" -B gui_probe.py linux-pp-tk >linux-pp-tk/gui.log 2>&1 || cat linux-pp-tk/gui.log
python3 -m zipfile -c /mnt/out/results.zip linux-pp-tk
sync
