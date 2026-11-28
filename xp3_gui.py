"""中文 XP3 桌面工具，使用 xp3_tool 的只读解析及安全提取实现。"""
import fnmatch
import json
import re
import random
import hashlib
import os
import sys
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import uuid
import xp3_tool as core

# Frozen one-file apps unpack code into a temporary directory; user data must persist.
BASE = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent

AUDIO_EXTENSIONS = frozenset({'.ogg', '.wav', '.mp3', '.flac', '.opus', '.m4a', '.aac', '.wma', '.aif', '.aiff'})
ALL_AUDIO = '全部音频'
ALL_RESOURCES = '全部资源'
DISPLAY_LIMIT = 2000


def is_audio(name):
    return Path(name).suffix.casefold() in AUDIO_EXTENSIONS


def infer_group(name):
    """Filename prefix heuristic, NOT speaker/person identification; casefold key."""
    parts = name.split('/')
    stem = Path(parts[-1]).stem
    stem = re.sub(r'[_\- .]+\d+[A-Za-z]?$', '', stem)
    prefix = re.sub(r'[\d\W_]+$', '', stem, flags=re.UNICODE).strip()
    if prefix:
        return prefix.casefold()
    return parts[-2].casefold() if len(parts) > 1 else '未分组'


voice_group = infer_group


def scan_catalog(inputs, recursive=True, stop=None):
    """Read complete indexes into (Path source, dict entry) pairs; never calls Tk."""
    items=[];errors=[]
    try:
        packages=core.discover(inputs,recursive)
        for package in packages:
            if stop is not None and stop.is_set():break
            try:
                with package.open('rb') as stream:
                    for entry in core.entries(stream):
                        if stop is not None and stop.is_set():break
                        items.append((package,entry))
            except Exception as exc:errors.append(package.name+': '+str(exc))
    except Exception as exc:errors.append(str(exc))
    return items,errors


def filter_items(items, group=ALL_AUDIO):
    """Return cached (source, entry) pairs, with exact group membership."""
    if group == ALL_RESOURCES:
        return list(items)
    return [(source, entry) for source, entry in items
            if is_audio(entry['name']) and (group == ALL_AUDIO or infer_group(entry['name']) == group)]


def preview_target(source, entry, packages, cache_root=None):
    """Validate independent cache against ALL package parents before writing."""
    core.safe_parts(entry['name'])
    if not is_audio(entry['name']):
        raise ValueError('仅支持普通音频文件的外部播放器试听。')
    root = core.no_links(Path(cache_root) if cache_root is not None else BASE / 'preview_cache')
    if any(core.inside(root.resolve(), Path(package).resolve().parent) for package in packages):
        raise ValueError('试听缓存不能位于任一输入资源包目录内；请将工具放在独立工作区。')
    token = hashlib.sha256((str(Path(source).resolve()) + '\0' + entry['name']).encode()).hexdigest()
    # A fresh leaf prevents an old/unverified cache file being handed to a player.
    return core.no_links(root / token / uuid.uuid4().hex / core.safe_parts(entry['name'])[-1])


class App:
    def __init__(self, root):
        self.root = root
        root.title('GalResourceTool · Galgame 资源提取工具')
        root.geometry('1000x700')
        root.minsize(800, 560)
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.inputs = []
        self.items = []
        self.packages = []
        self.row_items = {}
        self.group_keys = {}
        self.group = tk.StringVar(value=ALL_AUDIO)
        self.source = tk.StringVar()
        self.output = tk.StringVar(value=str(BASE / 'exports'))
        self.pattern = tk.StringVar(value='*')
        self.limit = tk.StringVar(value='5')
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value='选择输入后自动扫描；分组仅依据文件名前缀，不识别人物。提取默认最多 5 条。')
        outer = ttk.Frame(root, padding=14)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='GalResourceTool · 资源查看与提取', font=('Microsoft YaHei UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(outer, text='当前支持：标准 XP3 · 只读原包 · 默认不覆盖 · 不处理加密/保护变体').pack(anchor='w', pady=(3, 12))
        form = ttk.Frame(outer)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text='输入资源').grid(row=0,column=0,sticky='w',padx=(0,8))
        ttk.Entry(form,textvariable=self.source,state='readonly').grid(row=0,column=1,sticky='ew')
        ttk.Button(form,text='选择 XP3（可多选）',command=self.pick_files).grid(row=0,column=2,padx=4)
        ttk.Button(form,text='选择文件夹',command=self.pick_dir).grid(row=0,column=3)
        ttk.Label(form,text='输出位置').grid(row=1,column=0,sticky='w',pady=8)
        ttk.Entry(form,textvariable=self.output).grid(row=1,column=1,columnspan=2,sticky='ew',padx=(0,4))
        ttk.Button(form,text='浏览…',command=self.pick_output).grid(row=1,column=3,sticky='ew')
        filters = ttk.Frame(outer)
        filters.pack(fill='x',pady=6)
        ttk.Label(filters,text='文件筛选').pack(side='left')
        ttk.Entry(filters,textvariable=self.pattern,width=26).pack(side='left',padx=8)
        ttk.Label(filters,text='最多条数（空=全部）').pack(side='left')
        ttk.Entry(filters,textvariable=self.limit,width=9).pack(side='left',padx=8)
        self.recursive_box=ttk.Checkbutton(filters,text='搜索子文件夹',variable=self.recursive,command=self.scan)
        self.recursive_box.pack(side='left')
        groups = ttk.Frame(outer);groups.pack(fill='x',pady=6)
        ttk.Label(groups,text='文件名前缀分组').pack(side='left')
        self.group_box = ttk.Combobox(groups,textvariable=self.group,state='readonly',width=45,values=[ALL_AUDIO,ALL_RESOURCES])
        self.group_box.pack(side='left',padx=8)
        self.group_box.bind('<<ComboboxSelected>>',self.select_group)
        ttk.Label(outer,text='仅文件名分组，不识别人物；试听使用系统外部播放器（非内嵌播放）。').pack(anchor='w')
        buttons = ttk.Frame(outer)
        buttons.pack(fill='x')
        self.actions=[]
        for title,cmd in [('刷新扫描',self.scan),('预览文件',lambda:self.start(False)),('开始提取',lambda:self.start(True)),('试听所选',self.preview),('随机试听当前组',self.preview_random)]:
            b=ttk.Button(buttons,text=title,command=cmd);b.pack(side='left',padx=(0,8));self.actions.append(b)
        self.cancel=ttk.Button(buttons,text='停止（当前文件完成后）',command=self.stop.set,state='disabled')
        self.cancel.pack(side='left')
        ttk.Button(buttons,text='打开输出文件夹',command=self.open_output).pack(side='right')
        self.bar=ttk.Progressbar(outer,mode='indeterminate')
        self.bar.pack(fill='x',pady=10)
        table=ttk.Frame(outer);table.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(table,columns=('archive','name','size','state'),show='headings')
        for key,title,width in [('archive','资源包',130),('name','文件名',420),('size','大小 KiB',100),('state','状态',150)]:
            self.tree.heading(key,text=title);self.tree.column(key,width=width)
        scroll=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
        self.tree.bind('<Double-1>',lambda event:self.preview())
        ttk.Label(outer,textvariable=self.status,wraplength=930).pack(fill='x',pady=10)
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(80,self.poll)

    def pick_files(self):
        if self.busy:return
        values=filedialog.askopenfilenames(title='选择 XP3 资源包',filetypes=[('XP3 资源包','*.xp3')])
        if values:
            self.inputs=list(values);self.source.set('；'.join(values));self.scan()
    def pick_dir(self):
        if self.busy:return
        value=filedialog.askdirectory(title='选择包含 XP3 的资源文件夹')
        if value:
            self.inputs=[value];self.source.set(value);self.scan()
    def pick_output(self):
        if self.busy:return
        value=filedialog.askdirectory(title='选择游戏目录之外的输出位置')
        if value:self.output.set(value)
    def open_output(self):
        try:
            path=Path(self.output.get()).resolve()
            if not path.is_dir():raise ValueError('输出目录尚未创建，请先提取或选择已有文件夹。')
            os.startfile(str(path))
        except Exception as exc:messagebox.showerror('无法打开',str(exc))
    def close(self):
        if self.busy:
            messagebox.showinfo('正在处理','请先点击停止，等待当前文件处理完成后再关闭。');return
        self.root.destroy()
    def set_busy(self, value):
        self.busy=value
        for button in self.actions:button.configure(state='disabled' if value else 'normal')
        self.cancel.configure(state='normal' if value else 'disabled')
        self.group_box.configure(state='disabled' if value else 'readonly')
        self.recursive_box.configure(state='disabled' if value else 'normal')
        if value:self.stop.clear();self.bar.start()
        else:self.bar.stop()

    def scan(self):
        if self.busy:
            return
        if not self.inputs:return
        self.items=[];self.packages=[];self.row_items={}
        self.tree.delete(*self.tree.get_children())
        self.set_busy(True);self.status.set('正在后台扫描全部索引…')
        threading.Thread(target=self.scan_worker,args=(list(self.inputs),self.recursive.get()),daemon=True).start()

    def scan_worker(self, inputs, recursive):
        items=[];packages=[];errors=[]
        try:
            packages=core.discover(inputs,recursive)
            items,errors=scan_catalog(packages,False,self.stop)
        except Exception as exc:errors.append(str(exc))
        self.events.put(('scan_done',(items,packages,errors,self.stop.is_set())))

    def current_group(self):
        return self.group_keys.get(self.group.get(),ALL_AUDIO)

    def select_group(self, event=None):
        if self.busy:return
        self.pattern.set('*')
        self.render_items()

    def render_items(self):
        self.tree.delete(*self.tree.get_children());self.row_items={}
        pattern=self.pattern.get().strip().casefold() or '*'
        selected=[(source,entry) for source,entry in filter_items(self.items,self.current_group())
                  if fnmatch.fnmatchcase(entry['name'].casefold(),pattern)
                  or fnmatch.fnmatchcase(entry['name'].rsplit('/',1)[-1].casefold(),pattern)]
        for source,entry in selected[:DISPLAY_LIMIT]:
            iid=self.tree.insert('', 'end',values=(Path(source).name,entry['name'],f"{entry['size']/1024:.1f}",'索引'))
            self.row_items[iid]=(source,entry)
        self.status.set(f'当前分组 {len(selected)} 条；显示 {min(len(selected),DISPLAY_LIMIT)} 条（显示上限 {DISPLAY_LIMIT}，不受提取数量限制）。')

    def preview_random(self):
        if self.busy:return
        choices=[item for item in filter_items(self.items,self.current_group()) if is_audio(item[1]['name'])]
        if not choices:messagebox.showinfo('试听','当前分组没有音频。');return
        self.launch_preview(random.choice(choices))

    def preview(self):
        if self.busy:return
        selected=self.tree.selection()
        item=self.row_items.get(selected[0]) if selected else None
        if item is None:messagebox.showinfo('试听','请先选择扫描列表中的一条音频。');return
        self.launch_preview(item)

    def launch_preview(self, item):
        self.set_busy(True);self.status.set('正在只读导出试听文件，随后调用系统外部播放器…')
        threading.Thread(target=self.preview_worker,args=(item,list(self.packages)),daemon=True).start()

    def preview_worker(self, item, packages):
        try:
            source,entry=item
            target=preview_target(source,entry,packages)
            if self.stop.is_set():raise ValueError('已取消试听。')
            with Path(source).open('rb') as stream:
                result=core.extract_one(stream,entry,target,False)
            if result['status']!='extracted' or not result['checksum'].get('adler32_verified'):
                raise ValueError('试听文件未完成本次安全导出及校验，拒绝调用外部播放器。')
            if self.stop.is_set():raise ValueError('已取消试听。')
            os.startfile(str(target))
            self.events.put(('done','已调用系统外部播放器；播放由外部程序控制。'))
        except Exception as exc:self.events.put(('preview_error',str(exc)))

    def start(self,extract):
        if self.busy:return
        if not extract:
            self.render_items();return
        try:
            if not self.inputs:raise ValueError('请先选择资源包或文件夹。')
            text=self.limit.get().strip();limit=int(text) if text else None
            if limit is not None and limit<0:raise ValueError('最多条数不能小于零。')
            if extract and not self.output.get().strip():raise ValueError('请选择输出位置。')
            params=(list(self.inputs),self.recursive.get(),self.pattern.get().strip() or '*',limit,self.output.get(),extract)
            if extract and not messagebox.askokcancel('确认提取','仅用于你有权处理的资源。\n原游戏只读，已有文件跳过。\n请确认输出位置在整个游戏目录之外。'):return
        except ValueError as exc:messagebox.showerror('参数错误',str(exc));return
        self.set_busy(True);self.tree.delete(*self.tree.get_children());self.row_items={}
        self.status.set('正在读取资源索引…')
        selected={(str(Path(source).resolve()),entry['name']) for source,entry in filter_items(self.items,self.current_group())}
        threading.Thread(target=self.worker,args=params+(selected,),daemon=True).start()
    def worker(self,inputs,recursive,pattern,limit,output,extract,selected=None):
        records=[];errors=[];count=0;seconds=0;exported=0;skipped=0
        try:
            packages=core.discover(inputs,recursive)
            dest=None
            if extract:
                dest=core.no_links(Path(output))
                if any(core.inside(dest.resolve(),p.parent) for p in packages):
                    raise ValueError('输出位置不能在输入资源包所在目录及其子目录内。请选择独立工作文件夹。')
            for package in packages:
                if self.stop.is_set() or (limit is not None and count>=limit):break
                self.events.put(('status','读取：'+package.name))
                try:
                    with package.open('rb') as f:
                        entries=list(core.entries(f))
                        for entry in entries:
                            if self.stop.is_set() or (limit is not None and count>=limit):break
                            name=entry['name'];pat=pattern.casefold()
                            if selected is not None and (str(package.resolve()),name) not in selected:continue
                            if not (fnmatch.fnmatchcase(name.casefold(),pat) or fnmatch.fnmatchcase(name.rsplit('/',1)[-1].casefold(),pat)):continue
                            count+=1;state='匹配';record=dict(source=str(package),name=name,size=entry['size'])
                            if extract:
                                try:
                                    target=dest/core.archive_dir(package)
                                    target=target.joinpath(*core.safe_parts(name))
                                    result=core.extract_one(f,entry,target,False)
                                    record.update(result,output=str(target))
                                    if result['status']=='extracted':
                                        state='已提取并校验';exported+=1
                                        seconds+=(result['checksum'].get('audio') or {}).get('duration_seconds',0)
                                    else:state='已存在，跳过';skipped+=1
                                except Exception as exc:
                                    state='失败';record.update(status='error',error=str(exc));errors.append(str(exc))
                            records.append(record)
                            self.events.put(('row',(package.name,name,f"{entry['size']/1024:.1f}",state)))
                            self.events.put(('row_item',(package,entry)))
                except Exception as exc:errors.append(package.name+': '+str(exc))
            report=dict(files=records,errors=errors,cancelled=self.stop.is_set(),matched=count,extracted=exported,skipped=skipped,extracted_audio_seconds=seconds)
            report_path=None
            if extract:
                core.no_links(dest);dest.mkdir(parents=True,exist_ok=True)
                report_path=dest/('提取记录_'+uuid.uuid4().hex+'.json')
                core.no_links(report_path)
                with report_path.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
            summary=f"{'已停止' if self.stop.is_set() else '完成'}：匹配 {count} 条"
            if extract:summary+=f'，提取 {exported} 条，跳过 {skipped} 条，本次音频约 {seconds/60:.1f} 分钟。记录：{report_path}'
            if errors:summary+=f'；{len(errors)} 个错误：'+errors[0]
            self.events.put(('done',summary))
        except Exception as exc:self.events.put(('done','操作失败：'+str(exc)))
    def poll(self):
        for _ in range(250):
            try:kind,data=self.events.get_nowait()
            except queue.Empty:break
            if kind=='scan_done':
                self.items,self.packages,errors,cancelled=data
                counts={}
                for source,entry in self.items:
                    if is_audio(entry['name']):
                        key=infer_group(entry['name']);counts[key]=counts.get(key,0)+1
                audio_count=sum(counts.values())
                self.group_keys={f'{ALL_AUDIO} ({audio_count})':ALL_AUDIO,f'{ALL_RESOURCES} ({len(self.items)})':ALL_RESOURCES}
                for key in sorted(counts):self.group_keys[f'前缀：{key} ({counts[key]})']=key
                self.group_box.configure(values=list(self.group_keys))
                self.group.set(next(iter(self.group_keys)))
                self.set_busy(False);self.render_items()
                if errors or cancelled:self.status.set(self.status.get()+('；扫描已取消，索引不完整' if cancelled else '')+('；错误：'+'；'.join(errors) if errors else ''))
            elif kind=='preview_error':
                self.set_busy(False);self.status.set('外部播放器试听失败：'+data)
                messagebox.showerror('外部播放器试听失败',data)
            elif kind=='row':
                # Extraction progress is bounded too; restore the mapped catalog at done.
                self._last_row=None
                if len(self.tree.get_children())<DISPLAY_LIMIT:
                    self._last_row=self.tree.insert('', 'end', values=data)
            elif kind=='row_item':
                if self._last_row is not None:self.row_items[self._last_row]=data
            elif kind=='status':self.status.set(data)
            elif kind=='done':
                self.set_busy(False);self.render_items();self.status.set(data)
        self.root.after(80,self.poll)

if __name__=='__main__':
    root=tk.Tk()
    app=App(root)
    root.mainloop()
