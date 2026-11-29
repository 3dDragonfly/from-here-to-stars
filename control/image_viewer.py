"""Scrollable image viewer with cursor-centred zoom and bounded rendering."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from PIL import Image, ImageOps, ImageTk


class ImageViewer(ttk.Frame):
    def __init__(self, master, on_follow=None):
        super().__init__(master)
        self.source = None
        self.path = None
        self.following = True
        self.on_follow = on_follow
        self.scale = 1.
        self.offset = [0., 0.]
        self.fit_mode = True
        self._size = (1, 1)
        self._drag = None
        self._render_job = None
        self._photo = None
        tools = ttk.Frame(self)
        tools.pack(fill='x', pady=(0, 4))
        for text, command in [('Tilpas', self.fit), ('100 %', lambda: self.zoom_to(1.)),
                              ('−', lambda: self.zoom_by(1/1.25)), ('+', lambda: self.zoom_by(1.25))]:
            ttk.Button(tools, text=text, command=command, width=6 if len(text)>1 else 2).pack(side='left', padx=(0, 3))
        self.caption = tk.StringVar(value='Intet billede')
        ttk.Label(tools, textvariable=self.caption).pack(side='left', padx=5)
        ttk.Button(tools, text='Seneste', command=self.follow).pack(side='right')
        ttk.Button(tools, text='Åbn …', command=self.open_file).pack(side='right', padx=3)
        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, bg='#090e17', highlightthickness=0,
                                width=400, height=250, cursor='fleur')
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.horizontal = ttk.Scrollbar(body, orient='horizontal', command=self.xview)
        self.horizontal.grid(row=1, column=0, sticky='ew')
        self.vertical = ttk.Scrollbar(body, orient='vertical', command=self.yview)
        self.vertical.grid(row=0, column=1, sticky='ns')
        self.canvas.bind('<Configure>', self._resize)
        self.canvas.bind('<MouseWheel>', self._wheel)
        self.canvas.bind('<Button-4>', lambda e: self._wheel(e, 1))
        self.canvas.bind('<Button-5>', lambda e: self._wheel(e, -1))
        self.canvas.bind('<ButtonPress-1>', self._start_drag)
        self.canvas.bind('<B1-Motion>', self._pan)
        self.canvas.bind('<ButtonRelease-1>', lambda e: setattr(self, '_drag', None))
        self.canvas.bind('<Double-Button-1>', lambda e: self.fit())
        self.canvas.bind('<KeyPress-plus>', lambda e: self.zoom_by(1.25))
        self.canvas.bind('<KeyPress-minus>', lambda e: self.zoom_by(1/1.25))
        self.bind('<Destroy>', self._destroy, add='+')
        self._schedule()

    def load(self, path, preserve=False):
        path = Path(path)
        with Image.open(path) as image:
            source = ImageOps.exif_transpose(image).convert('RGB')
        keep = preserve and self.source is not None and source.size == self.source.size
        if self.source is not None:
            self.source.close()
        self.source, self.path = source, path
        if not keep:
            self.fit()
        else:
            self._clamp()
            self._schedule()

    def open_file(self):
        initial = self.path.parent if self.path else Path(__file__).resolve().parents[1]/'runtime'
        originals = initial/'Originals'
        if originals.is_dir():
            initial = originals
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), initialdir=initial,
            title='Åbn billede i fuld opløsning',
            filetypes=[('Billeder', '*.jpg *.jpeg *.png *.tif *.tiff *.bmp'), ('Alle filer', '*.*')])
        if path:
            try:
                self.load(path)
                self.following = False
            except (OSError, ValueError) as exc:
                from tkinter import messagebox
                messagebox.showerror('Billedet kunne ikke åbnes', str(exc), parent=self.winfo_toplevel())

    def follow(self):
        self.following = True
        if self.on_follow:
            self.on_follow()

    def _fit_scale(self):
        if self.source is None:
            return 1.
        return min(1., self._size[0]/self.source.width, self._size[1]/self.source.height)

    def fit(self):
        self.fit_mode = True
        self.scale = self._fit_scale()
        self.offset = [0., 0.]
        self._clamp()
        self._schedule()

    def image_point(self, x, y):
        return ((x-self.offset[0])/self.scale, (y-self.offset[1])/self.scale)

    def zoom_by(self, factor, anchor=None):
        self.zoom_to(self.scale*factor, anchor)

    def zoom_to(self, scale, anchor=None):
        if self.source is None:
            return
        x, y = anchor or (self._size[0]/2, self._size[1]/2)
        ix, iy = self.image_point(x, y)
        self.scale = max(min(self._fit_scale(), .05), min(16., scale))
        self.fit_mode = False
        self.offset = [x-ix*self.scale, y-iy*self.scale]
        self._clamp()
        self._schedule()

    def _clamp(self):
        if self.source is None:
            return
        for axis, (viewport, pixels) in enumerate(zip(self._size, self.source.size)):
            span = pixels*self.scale
            self.offset[axis] = (viewport-span)/2 if span <= viewport else max(viewport-span, min(0., self.offset[axis]))

    def _resize(self, event):
        old = self._size
        centre = self.image_point(old[0]/2, old[1]/2)
        self._size = (max(1, event.width), max(1, event.height))
        if self.fit_mode:
            self.fit()
        else:
            self.offset = [self._size[i]/2-centre[i]*self.scale for i in range(2)]
            self._clamp()
            self._schedule()

    def _wheel(self, event, direction=None):
        steps = direction if direction is not None else max(-4., min(4., event.delta/120))
        self.zoom_by(1.25**steps, (event.x, event.y))
        return 'break'

    def _start_drag(self, event):
        self.canvas.focus_set()
        self._drag = (event.x, event.y)

    def _pan(self, event):
        if self._drag is None or self.source is None:
            return
        self.offset[0] += event.x-self._drag[0]
        self.offset[1] += event.y-self._drag[1]
        self._drag = (event.x, event.y)
        self._clamp()
        self._schedule()

    def _scroll(self, axis, *args):
        if self.source is None:
            return
        self.fit_mode = False
        span = self.source.size[axis]*self.scale
        if args[0] == 'moveto':
            self.offset[axis] = -float(args[1])*span
        else:
            step = self._size[axis]*.9 if args[2] == 'pages' else 40
            self.offset[axis] -= int(args[1])*step
        self._clamp()
        self._schedule()

    def xview(self, *args):
        self._scroll(0, *args)

    def yview(self, *args):
        self._scroll(1, *args)

    def _schedule(self):
        if self._render_job is None:
            self._render_job = self.after_idle(self._render)

    def _render(self):
        self._render_job = None
        self.canvas.delete('all')
        if self.source is None:
            self.canvas.create_text(self._size[0]/2, self._size[1]/2,
                text='Forhåndsvisningen vises her\n\nMusehjul: zoom · Træk: flyt · Dobbeltklik: tilpas',
                fill='#8ca2bc', font=('Segoe UI', 12), justify='center', width=max(100,self._size[0]-30))
            return
        # Render only the viewport, even at 1600% on a full-resolution image.
        # Pixel boundaries remain visible at 100% and above.
        inverse = 1/self.scale
        image = self.source.transform(self._size, Image.Transform.AFFINE,
            (inverse, 0, -self.offset[0]*inverse, 0, inverse, -self.offset[1]*inverse),
            resample=Image.Resampling.NEAREST if self.scale>=1 else Image.Resampling.BICUBIC,
            fillcolor='#090e17')
        self._photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.create_image(0, 0, image=self._photo, anchor='nw')
        for axis, scrollbar in enumerate((self.horizontal, self.vertical)):
            span = self.source.size[axis]*self.scale
            start = max(0., -self.offset[axis]/span)
            scrollbar.set(start, min(1., start+self._size[axis]/span))
        self.caption.set(f'{self.scale*100:.0f} % · {self.source.width}×{self.source.height}')

    def _destroy(self, event):
        if event.widget is self:
            if self._render_job is not None:
                self.after_cancel(self._render_job)
                self._render_job = None
            if self.source is not None:
                self.source.close()
                self.source = None


def display_source(preview):
    """Use the matching full-size RAW-stack rendering when it exists."""
    preview = Path(preview)
    if preview.name == 'AstroCam-v04-preview.jpg':
        selected = preview.with_name('AstroCam-v04-selected.png')
        if selected.is_file():
            return selected
    return preview
