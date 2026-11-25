import ctypes
import json
import sys
import tkinter as tk

ctypes.windll.shcore.SetProcessDpiAwareness(2)
log = {'press': None, 'release': None, 'moves': 0, 'slider': 0, 'presses': 0, 'releases': 0, 'points': []}
root = tk.Tk()
root.title('win-fast drag test')
root.geometry('900x520+260+180')
root.configure(bg='#16161a')
canvas = tk.Canvas(root, width=900, height=380, bg='#1e1e24', highlightthickness=0)
canvas.pack()
box = canvas.create_rectangle(80, 150, 180, 250, fill='#f0f0f4', outline='')
canvas.create_rectangle(680, 130, 820, 270, outline='#6a6a74', dash=(6, 4), width=2)
state = {'grab': None, 'last': None}


def save():
    log['box'] = canvas.coords(box)
    with open(sys.argv[1], 'w', encoding='utf-8') as f:
        json.dump(log, f)


def press(e):
    log['press'] = [e.x, e.y]
    log['presses'] += 1
    log['points'] = [[e.x, e.y]]
    x0, y0, x1, y1 = canvas.coords(box)
    state['grab'] = (e.x - x0, e.y - y0) if x0 <= e.x <= x1 and y0 <= e.y <= y1 else None
    state['last'] = (e.x, e.y)
    save()


def motion(e):
    log['moves'] += 1
    if len(log['points']) < 4000:
        log['points'].append([e.x, e.y])
    if state['last']:
        canvas.create_line(*state['last'], e.x, e.y, fill='#30d158', width=3)
    state['last'] = (e.x, e.y)
    if state['grab']:
        canvas.coords(box, e.x - state['grab'][0], e.y - state['grab'][1], e.x - state['grab'][0] + 100, e.y - state['grab'][1] + 100)


def release(e):
    log['release'] = [e.x, e.y]
    log['releases'] += 1
    state['grab'] = state['last'] = None
    save()


def slid(value):
    log['slider'] = int(float(value))
    save()


canvas.bind('<ButtonPress-1>', press)
canvas.bind('<B1-Motion>', motion)
canvas.bind('<ButtonRelease-1>', release)
slider = tk.Scale(root, from_=0, to=100, orient='horizontal', length=700, command=slid, bg='#16161a', fg='#f0f0f4',
                  troughcolor='#2a2a32', highlightthickness=0, sliderlength=40, width=26)
slider.pack(pady=30)
save()
root.mainloop()
