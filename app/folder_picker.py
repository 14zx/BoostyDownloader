"""Native Windows folder picker, launched as a separate local process."""
import json
import sys
from pathlib import Path
from tkinter import Tk, filedialog

def main():
    root=Tk()
    root.withdraw()
    root.attributes("-topmost",True)
    p=Path(sys.argv[1]) if len(sys.argv)>1 else Path.home()
    while not p.is_dir() and p!=p.parent:
        p=p.parent
    selected=filedialog.askdirectory(parent=root,title="Boosty Downloader — папка для загрузки",initialdir=str(p),mustexist=True)
    root.destroy()
    sys.stdout.buffer.write(json.dumps(selected,ensure_ascii=False).encode("utf-8"))

if __name__=="__main__":
    main()
