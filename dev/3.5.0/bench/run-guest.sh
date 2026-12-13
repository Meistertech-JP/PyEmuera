#!/bin/sh
set -eu
mkdir -p /tmp/p0
cd /tmp/p0
export PYTHONHASHSEED=350 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
python3 -m zipfile -e /mnt/in/p0.zip .
cat /etc/alpine-release
uname -rm
Xvfb :83 -screen 0 1280x860x24 >/tmp/x.log 2>&1 &
export DISPLAY=:83
sleep 1
pp=/root/pyemuera-review05/pypy/pypy3.12-v8.1.1-linux64/bin/pypy3.12
saveout() {
 python3 -m zipfile -c /mnt/out/results.zip linux-*
 sync
}
trap saveout EXIT
mkdir linux-cp linux-pp
python3 -B gui_probe.py linux-cp >linux-cp/gui.log 2>&1 || cat linux-cp/gui.log
python3 -B measure.py linux-cp
python3 -B initial.py linux-cp >/dev/null
if test -x "$pp"; then
 "$pp" -B gui_probe.py linux-pp >linux-pp/gui.log 2>&1 || cat linux-pp/gui.log
 "$pp" -B measure.py linux-pp
else
 find /root -name 'pypy3*'
fi
