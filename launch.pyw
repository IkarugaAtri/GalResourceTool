"""Launch source GUI without a console when associated with pythonw.exe on Windows."""
import tkinter as tk
from xp3_gui import App

if __name__ == '__main__':
    root = tk.Tk()
    app = App(root)
    root.mainloop()
