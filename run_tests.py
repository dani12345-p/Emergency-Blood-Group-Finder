import sys, traceback
sys.path.insert(0,"tests"); import test_lifelink as t
names=[n for n in dir(t) if n.startswith("test_")]; passed=0
for n in sorted(names):
    try: getattr(t,n)(); print("PASS",n); passed+=1
    except Exception: print("FAIL",n); traceback.print_exc()
print(f"{passed}/{len(names)} passed"); sys.exit(0 if passed==len(names) else 1)
