import sys,runpy,traceback
with open(sys.argv[1]+'.log','w',encoding='utf8') as log:
    sys.stdout=sys.stderr=log
    try:
        runpy.run_path({'native2':'native.py', 'settings':'settings.py'}.get(sys.argv[1], 'gui_probe.py'),run_name='__main__')
    except Exception:
        traceback.print_exc()
        sys.exit(1)
