# Independent chats never restore or move the main window. A separate explicit
# verifiedPark action can minimize a visible main window. Optional redraw
# requires the original ticket and a tool window entirely outside all screens.
. (Join-Path $PSScriptRoot 'wechat_background.ps1')
. (Join-Path $PSScriptRoot 'wechat_inbox.ps1')
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Text;
using System.Drawing;
using System.Runtime.InteropServices;
[ComImport,Guid("56FDF342-FD6D-11D0-958A-006097C9A090"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IChatTaskbar {
    void HrInit();
    void AddTab(IntPtr hwnd);
    void DeleteTab(IntPtr hwnd);
}
public static class ChatBinding {
    [StructLayout(LayoutKind.Sequential)] struct Box { public int Left,Top,Right,Bottom; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Box r);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h,uint cmd);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromRect(ref Box r,uint flags);
    [StructLayout(LayoutKind.Sequential)] struct MonitorInfo { public int Size; public Box Monitor,Work; public int Flags; }
    [DllImport("user32.dll")] static extern bool GetMonitorInfo(IntPtr monitor,ref MonitorInfo info);
    [DllImport("user32.dll")] static extern int GetWindowLongW(IntPtr h,int index);
    [DllImport("user32.dll",SetLastError=true)] static extern int SetWindowLongW(IntPtr h,int index,int style);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int height, uint flags);
    const int Mask=0x40080, Tool=0x80;
    public static bool Normal(IntPtr h) {
        return IsWindowVisible(h) && !IsIconic(h) && !IsZoomed(h) && IsWindowEnabled(h) && (GetWindowLongW(h,-20)&8)==0;
    }
    public static int Bits(IntPtr h) { return GetWindowLongW(h,-20)&Mask; }
    public static bool Offscreen(IntPtr h) {
        Box b;
        return GetWindowRect(h,out b) && b.Right>b.Left && b.Bottom>b.Top &&
            MonitorFromRect(ref b,0)==IntPtr.Zero;
    }
    public static bool Parked(IntPtr h) {
        return Normal(h) && Bits(h)==Tool && Offscreen(h);
    }
    // Closing the main window can also clear WS_VISIBLE on an owned chat.
    // Passive access still requires the verified off-screen tool-window style.
    public static bool HiddenParked(IntPtr h) {
        return !IsWindowVisible(h) && !IsIconic(h) && !IsZoomed(h) && IsWindowEnabled(h)
            && (GetWindowLongW(h,-20)&8)==0 && Bits(h)==Tool && Offscreen(h);
    }
    public static bool ResumeParked(IntPtr h,string ticket) {
        if (!Match(h,ticket) || !HiddenParked(h)) return false;
        // NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | SHOWWINDOW | NOOWNERZORDER.
        // The independent window remains outside every monitor, with no taskbar
        // button. Do not restore an iconic window or ask WeChat to open a chat.
        if (!SetWindowPos(h,IntPtr.Zero,0,0,0,0,0x257)) return false;
        return Match(h,ticket) && Parked(h);
    }
    // A detached chat can have a separate pin/title bar above the chat name.
    public static bool LowerHeading(Bitmap b,double s) {
        int ink=0;
        for(int y=(int)(54*s);y<(int)(63*s);y++)
            for(int x=(int)(12*s);x<(int)(108*s);x++) {
                var p=b.GetPixel(x,y);
                if(p.R<140 && p.G<140 && p.B<140 && ++ink>=6*s*s) return true;
            }
        return false;
    }
    static bool ButtonFill(Color c,bool enabled) {
        if(enabled) return c.G>112 && c.G>c.R+60 && c.G>c.B+18;
        return c.G>=208 && c.G<=242 && Math.Abs(c.R-c.G)<=6 && Math.Abs(c.B-c.G)<=6;
    }
    // Locate the padding above and below the label, independent of the window
    // border and DPI. Reject disconnected or clipped buttons.
    public static Rectangle FindButton(Bitmap b,double s,bool enabled) {
        if(s<=0 || b.Width<130*s || b.Height<90*s) return Rectangle.Empty;
        int x0=b.Width-(int)(126*s), x1=b.Width-(int)(4*s);
        int y0=b.Height-(int)(78*s), y1=b.Height-(int)(4*s);
        int l=x1,t=y1,r=x0,d=y0, rows=0;
        for(int y=y0;y<y1;y++) {
            int x=x0;
            while(x<x1) {
                if(!ButtonFill(b.GetPixel(x,y),enabled)) {x++;continue;}
                int begin=x;
                while(x<x1 && ButtonFill(b.GetPixel(x,y),enabled)) x++;
                if(begin==x0 || x==x1 || x-begin<40*s || x-begin>96*s) continue;
                l=Math.Min(l,begin);r=Math.Max(r,x);t=Math.Min(t,y);d=y+1;rows++;
            }
        }
        int w=r-l,h=d-t;
        if(rows<5*s || w<43*s || w>96*s || h<19*s || h>44*s || w<1.5*h || w>3.7*h ||
           t<=y0 || d>=y1) return Rectangle.Empty;
        int fill=0;
        for(int y=t;y<d;y++) for(int x=l;x<r;x++)
            if(ButtonFill(b.GetPixel(x,y),enabled)) fill++;
        if(fill<.63*w*h) return Rectangle.Empty;
        return Rectangle.FromLTRB(l,t,r,d);
    }
    // OCR sometimes splits the two Chinese glyphs into radicals. Compare a
    // tight 2-character crop to locally rendered text, never accept approximate
    // OCR strings, a solid rectangle or the button colour alone.
    static bool[] Glyphs(Bitmap b,int x,int y,int w,int h,bool light,int cutoff=197) {
        bool[,] mask=new bool[w,h];
        int l=w,t=h,r=-1,d=-1;
        for(int j=0;j<h;j++) for(int i=0;i<w;i++){
            Color c=b.GetPixel(x+i,y+j);
            if(light ? c.R>cutoff && c.G>190 && c.B>cutoff :
                    c.R<cutoff && c.G<cutoff && c.B<cutoff && Math.Abs(c.G-c.R)<45) {
                mask[i,j]=true;
                l=Math.Min(l,i); t=Math.Min(t,j); r=Math.Max(r,i); d=Math.Max(d,j);
            }
        }
        if(l<1 || t<1 || r>=w-1 || d>=h-1 || r-l<16 || d-t<8 ||
           r-l<1.5*(d-t) || r-l>2.65*(d-t)) return null;
        var data=new bool[32*16];
        for(int j=0;j<16;j++) for(int i=0;i<32;i++)
            data[j*32+i]=mask[l+(int)((i+.5)*(r-l+1)/32),t+(int)((j+.5)*(d-t+1)/16)];
        return data;
    }
    public static bool SendLabel(Bitmap b,double s,bool light) {
        var rect=FindButton(b,s,light);
        if(!rect.IsEmpty) {
            rect.Inflate(-(int)(5*s),-(int)(2*s));
            foreach(int cut in light ? new int[]{100,152,202,60} : new int[]{218,197,184})
                if(Compare(Glyphs(b,rect.X,rect.Y,rect.Width,rect.Height,light,cut))) return true;
            return false;
        }
        if(light) return false;
        return Compare(Glyphs(b,b.Width-(int)(92*s),b.Height-(int)(59*s),(int)(63*s),(int)(32*s),false));
    }
    static readonly System.Collections.Generic.List<bool[]> models = new System.Collections.Generic.List<bool[]>();
    static bool Compare(bool[] label,string text="发送") {
        if(label==null) return false;
        bool cache=text=="发送";
        if(cache && models.Count>0) return models.Exists(a=>SameLabel(a,label));
        bool match=false;
        using(var model=new Bitmap(160,72))
        using(var g=Graphics.FromImage(model)){
            foreach(int hint in new int[]{1,3,5,0})
            foreach(string family in new string[]{"Microsoft YaHei UI","Microsoft YaHei"})
            foreach(float pixels in new float[]{12,13,14,15,16,17,52f/3,18,20,21,22,24,26,28,30,32}){
                g.TextRenderingHint=(System.Drawing.Text.TextRenderingHint)hint;
                g.Clear(Color.White);
                using(var font=new Font(family,pixels,FontStyle.Regular,GraphicsUnit.Pixel))
                    g.DrawString(text,font,Brushes.Black,5,5);
                var a=Glyphs(model,0,0,160,72,false);
                if(a==null) continue;
                if(cache) models.Add(a);
                if(SameLabel(a,label)) {match=true;if(!cache) return true;}
            }
        }
        return match;
    }
    public static bool ShortHeading(Bitmap b,double s,int top,int span,int height,string name) {
        if(name.Length!=2) return false;
        return Compare(Glyphs(b,(int)(5*s),(int)(top*s),(int)(span*s),(int)(height*s),false),name);
    }
    static bool SameLabel(bool[] a,bool[] label) {
        int common=0,total=0;
        for(int k=0;k<a.Length;k++){
            if(a[k] && label[k])common++;
            if(a[k] || label[k])total++;
        }
        return common>=55 && common>.78*total;
    }
    static void Taskbar(IntPtr h,bool add) {
        var o=(IChatTaskbar)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("56FDF344-FD6D-11D0-958A-006097C9A090")));
        try {
            o.HrInit();
            if (add) o.AddTab(h); else o.DeleteTab(h);
        } finally {Marshal.ReleaseComObject(o);}
    }
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    public static string CleanName(string name) {
        // WeChat sometimes prefixes the displayed caption with DEL, space, DEL.
        // Only remove this non-printing prefix, never digits or emoji.
        return (name??"").TrimStart('\x7f',' ');
    }
    public static bool MainWindow(IntPtr h,uint pid) {
        uint actual;
        if (GetWindowThreadProcessId(h,out actual)==0 || actual!=pid || GetWindow(h,4)!=IntPtr.Zero ||
            (GetWindowLongW(h,-20)&Tool)!=0) return false;
        string cls=Class(h),name=CleanName(Title(h));
        return (cls=="mmui::MainWindow" ||
                System.Text.RegularExpressions.Regex.IsMatch(cls,@"^Qt[0-9A-Za-z_]*QWindowIcon$")) &&
               (name=="微信" || name=="Weixin" || name=="WeChat");
    }
    // Never change WS_VISIBLE, window styles, placement or focus for the main
    // window. The taskbar item is independent of WeChat's own tray icon.
    public static bool MainButton(IntPtr h,uint pid,string ticket,bool remove) {
        string tag="OrcaWeChat.Minimized."+ticket;
        uint actual;
        if (GetWindowThreadProcessId(h,out actual)==0 || actual!=pid) return !remove;
        if (!remove) {
            if (GetProp(h,tag)!=new IntPtr(1)) return true;
            if (IsWindowVisible(h)) Taskbar(h,true);
            RemoveProp(h,tag);
            return true;
        }
        if (!IsWindowVisible(h) || !IsIconic(h) || !IsWindowEnabled(h) || !MainWindow(h,pid) ||
            !SetProp(h,tag,new IntPtr(1))) return false;
        bool ok=false;
        try {
            if (!IsIconic(h) || !IsWindowVisible(h) || GetProp(h,tag)!=new IntPtr(1)) return false;
            Taskbar(h,false);
            ok=GetProp(h,tag)==new IntPtr(1) && IsWindowVisible(h) && IsIconic(h);
            return ok;
        } finally {
            if (!ok && GetProp(h,tag)==new IntPtr(1)) {
                if (IsWindowVisible(h)) Taskbar(h,true);
                RemoveProp(h,tag);
            }
        }
    }
    public static bool Layout(IntPtr h,string ticket,bool restore,int x,int y,int oldBits,bool wasOnScreen) {
        Box b;
        if (!Match(h,ticket) || !GetWindowRect(h,out b)) return false;
        if (!restore && !Normal(h)) return false;
        int width=b.Right-b.Left, height=b.Bottom-b.Top;
        if (!restore) {
            x=GetSystemMetrics(76)-width-384; // left of the entire virtual screen
            y=GetSystemMetrics(77)+32;
            if (x < -32000 || x+width>=GetSystemMetrics(76)) return false;
        } else if (wasOnScreen) {
            Box saved=new Box{Left=x,Top=y,Right=x+width,Bottom=y+height};
            if (MonitorFromRect(ref saved,0)==IntPtr.Zero) { x=32; y=32; }
        }
        int wanted=restore ? oldBits&Mask : Tool;
        int style=GetWindowLongW(h,-20);
        if ((style&Mask)!=wanted) SetWindowLongW(h,-20,(style&~Mask)|wanted);
        if (Bits(h)!=wanted || !Match(h,ticket)) return false;
        // NOSIZE | NOZORDER | NOACTIVATE | FRAMECHANGED | NOOWNERZORDER
        if (!SetWindowPos(h,IntPtr.Zero,x,y,0,0,0x235)) return false;
        if (!restore) {
            if (!Parked(h)) return false;
            if ((oldBits&Tool)==0) Taskbar(h,false);
        } else if ((oldBits&Tool)==0 && IsWindowVisible(h) &&
                   (GetWindow(h,4)==IntPtr.Zero || (oldBits&0x40000)!=0)) Taskbar(h,true);
        return true;
    }
    // Explicit user action for one tagged, detached conversation only. A
    // saved origin can itself be off-screen after a monitor is disconnected.
    public static bool Recover(IntPtr h,string ticket,int x,int y,int oldBits) {
        Box r;
        if (!Match(h,ticket) || IsIconic(h) || IsZoomed(h) || !GetWindowRect(h,out r)) return false;
        int w=r.Right-r.Left, height=r.Bottom-r.Top;
        if(w<=0 || height<=0) return false;
        var desired=new Box{Left=x,Top=y,Right=x+w,Bottom=y+height};
        var info=new MonitorInfo{Size=Marshal.SizeOf(typeof(MonitorInfo))};
        if(!GetMonitorInfo(MonitorFromRect(ref desired,1),ref info)) return false;
        x=Math.Max(info.Work.Left,Math.Min(x,info.Work.Right-w));
        y=Math.Max(info.Work.Top,Math.Min(y,info.Work.Bottom-height));
        bool hidden=!IsWindowVisible(h);
        if(!Layout(h,ticket,true,x,y,oldBits,true) || !Match(h,ticket)) return false;
        if(!SetWindowPos(h,IntPtr.Zero,x,y,0,0,0x251) || !Match(h,ticket)) return false;
        if(hidden && (oldBits&Tool)==0 && (GetWindow(h,4)==IntPtr.Zero || (oldBits&0x40000)!=0)) Taskbar(h,true);
        return IsWindowVisible(h) && !IsIconic(h) && !Offscreen(h) && Bits(h)==(oldBits&Mask);
    }
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder s,int n);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool SetProp(IntPtr h,string name,IntPtr value);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr GetProp(IntPtr h,string name);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr RemoveProp(IntPtr h,string name);
    public static string Title(IntPtr h) {
        var b=new StringBuilder(512); GetWindowText(h,b,512); return b.ToString();
    }
    public static string Class(IntPtr h) {
        var b=new StringBuilder(256); GetClassName(h,b,256); return b.ToString();
    }
    // A window-specific cookie disappears with the window. Neither a recycled
    // handle nor a process restart can silently inherit a ticket.
    static string Key(string ticket) {return "OrcaWeChat.Single."+ticket;}
    public static bool Mark(IntPtr h,string ticket) {return SetProp(h,Key(ticket),new IntPtr(1));}
    public static bool Match(IntPtr h,string ticket) {return GetProp(h,Key(ticket))==new IntPtr(1);}
    public static void Forget(IntPtr h,string ticket) {RemoveProp(h,Key(ticket));}
}
'@
function Get-LinkOwners {
    @(Get-Process -Name Weixin -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
}
function Test-SingleClass([IntPtr]$Hwnd) {
    $class=[ChatBinding]::Class($Hwnd)
    return $class -ceq 'mmui::ChatSingleWindow' -or $class -cmatch '^Qt[0-9A-Za-z_]*QWindowIcon$'
}
function Test-LinkOwner($Link) {
    $owner=[uint32]0
    $null=[WeChatScreen]::GetWindowThreadProcessId([IntPtr]$Link.hwnd,[ref]$owner)
    return $owner -eq $Link.process -and $owner -in $owners -and
        [ChatBinding]::Match([IntPtr]$Link.hwnd,$Link.ticket)
}
function Test-LinkLabel([string]$Label,$Link,[switch]$Header) {
    $Label=[ChatBinding]::CleanName($Label)
    $clean=[ChatBinding]::CleanName([string]$Link.target)
    $pattern='^'+[regex]::Escape($clean)
    if ($Link.kind -eq 'group') {
        $pattern+='\s*[(（]\s*\d+\s*[)）]'
        if (-not $Header -and $Label -ceq $clean) { return $true }
    }
    return $Label -cmatch ($pattern+'$')
}

# Only an explicit desktop preview can accept imperfect OCR. The person sees the
# image and the full native title before parking. The saved digest covers the
# exact pixels, native name, type, PID and HWND. Neither the PNG nor OCR output
# is stored. A changed image invalidates the binding even if OCR still matches.
function Get-LinkHeader($Link,$Frame,[switch]$Preview) {
    $span=[Math]::Min(365,$width-150)
    $top=6;$band=51
    if ([ChatBinding]::LowerHeading($Frame,$scale)) { $top=32;$band=42 }
    $area=[Drawing.Rectangle]::new([int](5*$scale),[int]($top*$scale),[int]($span*$scale),[int]($band*$scale))
    $image=$Frame.Clone($area,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $stream=[IO.MemoryStream]::new()
    try {
        $image.Save($stream,[Drawing.Imaging.ImageFormat]::Png)
        $bytes=$stream.ToArray()
    } finally { $stream.Dispose(); $image.Dispose() }
    $identity="$($Link.process)|$($Link.hwnd)|$($Link.kind)|$($Link.target)|"+(Get-ReplyHash $bytes)
    $digest=Get-ReplyHash ([Text.Encoding]::UTF8.GetBytes($identity))
    if (-not $Preview) {
        if ($digest -cne $Link.proof) {
            if ($instantPicture) {throw '独立窗口或标题与确认时不同，请重新核对。'}
            throw '独立窗口的标题画面与确认时不同。请在「托盘会话」点「重新核对标题」，或本次用主窗口发送。'
        }
        return
    }
    $label=$Link.target -creplace '[^\p{L}\p{N}]',''
    foreach ($zoom in @(3,2,1,4)) {
        $lines=@(Read-Zone 5 $top $span $band -Frame $Frame -Zoom $zoom -Gain 1 -Bias 0)
        if ($lines.Count -ne 1 -or $lines[0].X -ge 82 -or $lines[0].Right -ge $span-2) {continue}
        $text=$lines[0].Text
        if ($text -match '…|\.\.\.') {continue}
        $hasCount=($text -replace '\s','') -match '[(（]\d+[)）]$'
        if ($hasCount -ne ($Link.kind -eq 'group')) {continue}
        $ok=Test-LinkLabel $text $Link -Header
        $read=($text -replace '[(（][\s\d]+[)）]$','') -creplace '[^\p{L}\p{N}]',''
        # A shared fragment can offer a preview but can never authorize a send.
        for ($i=0; -not $ok -and $i+1 -lt $label.Length; $i++) {
            $ok=$read.Contains($label.Substring($i,2))
        }
        if ($ok) {
            return @{target=$Link.target;proof=$digest;png=[Convert]::ToBase64String($bytes)}
        }
    }
    if ($Link.kind -eq 'friend' -and $Link.target -cmatch '^[\p{IsCJKUnifiedIdeographs}]{2}$' -and
        [ChatBinding]::ShortHeading($Frame,$scale,$top,$span,$band,$Link.target)) {
        return @{target=$Link.target;proof=$digest;png=[Convert]::ToBase64String($bytes)}
    }
    throw '未能核对独立窗口的标题和类型，请检查好友或群聊选项，确保标题完整可见。'
}
function Assert-LinkIdentity($Link) {
    Assert-Background
    if ($instantPicture) {
        # Only the local, one-use preview path. No persisted binding, window
        # property, activation, move or parking operation is needed here.
        if ($handle.ToInt64() -ne $Link.hwnd -or $windows[0].Id -ne $Link.process -or
            -not (Test-SingleClass $handle) -or -not (Test-LinkLabel ([ChatBinding]::Title($handle)) $Link)) {
            throw '独立聊天已关闭或标题已变化，请重新核对。'
        }
        return
    }
    if (-not (Test-LinkOwner $Link) -or -not (Test-SingleClass $handle) -or
        -not (Test-LinkLabel ([ChatBinding]::Title($handle)) $Link)) {
        throw '独立聊天已关闭或标题已变化，请解除后重新绑定。'
    }
    if ($Link.onsite -and -not [ChatBinding]::Normal($handle)) {
        Stop-LinkCheck '绑定的独立聊天已隐藏、最小化或置顶。请恢复普通窗口，切回助手后重新检查。'
    }
    if ($requireParked -and $Link.proof -and [ChatBinding]::HiddenParked($handle)) { return }
    if (-not [ChatBinding]::Normal($handle) -or ($requireParked -and -not [ChatBinding]::Parked($handle))) {
        throw '独立聊天已离开托管位置或已最小化，已停止。请在「托盘会话」中重新托管。'
    }
}
function Get-LinkButton($Frame) {
    $box=[ChatBinding]::FindButton($Frame,$scale,$true)
    $enabled=-not $box.IsEmpty
    if (-not $enabled) { $box=[ChatBinding]::FindButton($Frame,$scale,$false) }
    if ($box.IsEmpty) {
        # Some themes show a plain label on the inactive composer. This may
        # validate the page, but will never supply an actionable click point.
        $x=$width-115; $y=$height-68; $w=110; $h=55
    } else {
        $x=[int]($box.X/$scale); $y=[int]($box.Y/$scale)
        $w=[int]($box.Width/$scale); $h=[int]($box.Height/$scale)
    }
    $matched=[ChatBinding]::SendLabel($Frame,$scale,$enabled)
    if (-not $matched) {
        foreach ($zoom in @(2,3,1,4)) {
            $lines=@(Read-Zone $x $y $w $h -Frame $Frame -Zoom $zoom -Gain 1 -Bias 0)
            if ($lines.Count -eq 1 -and ($lines[0].Text -replace '\s','') -match '^(?:发送|傳送|Send)(?:\(S\))?$') {
                $matched=$true; break
            }
        }
    }
    if (-not $matched) { throw '未能识别独立聊天右下角的「发送」文字。请使用浅色主题并确认工具栏完整显示。' }
    return @{enabled=$enabled; x=[int](($box.X+$box.Width/2)/$scale); y=[int](($box.Y+$box.Height/2)/$scale)}
}
function Assert-LinkPage($Link,$Probe=$null) {
    Assert-LinkIdentity $Link
    $frame=Get-PageFrame
    try {
        if (-not [WeChatScreen]::HasDetail($frame)) {
            if ($instantPicture) {throw '独立聊天没有提供可读画面，已停止本次操作。'}
            throw '独立聊天没有提供可读画面。可在「托盘会话」中点击「找回窗口」。'
        }
        if ($Probe) { $Probe.detail=$true }
        if ($Link.proof) {
            Get-LinkHeader $Link $frame
        } else {
            # R8 bindings have never been visually confirmed.
            $matched=$false
            foreach ($zone in @(@(4,9,64),@(4,25,47),@(4,1,42))) {
                $lines=@(Read-Zone $zone[0] $zone[1] ([Math]::Min($width-135,380)) $zone[2] -Frame $frame -Zoom 3 -Gain 1 -Bias 0 |
                    Where-Object { $_.X -lt 82 -and (Test-LinkLabel $_.Text $Link -Header) })
                if ($lines.Count -eq 1) {$matched=$true; break}
            }
            if (-not $matched) { throw '旧绑定的标题未能核对。请点击「找回窗口」，再用标题原图重新绑定。' }
        }
        $null=Get-LinkButton $frame
    } finally { $frame.Dispose() }
    Assert-LinkIdentity $Link
}
function Stop-LinkCheck([string]$Message) {
    # Mark a recoverable failure only in the read-only phase. Never use this
    # after focusing the composer, writing a draft or invoking the button.
    $failure=[InvalidOperationException]::new($Message)
    $failure.Data['linkCheckPaused']=$true
    throw $failure
}
function Get-LinkControls($Link,[switch]$Checking) {
    # An HWND with an unknown or recycled identity must not even be probed.
    if (-not $requireParked -or $Link.proof -cnotmatch '^[a-f0-9]{64}$') {throw '需要先核对独立窗口的标题原图。'}
    Assert-LinkIdentity $Link
    try {
        if (-not ('QuietControls' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'QuietControls.cs') }
        if (-not $controlSource.client) {
            $controlSource.client=[QuietControls]::new($handle,$Link.process,$true)
        }
        $client=$controlSource.client
        $client.Read()
    } catch {
        if ($Checking) {
            if (-not $Link.keep -and [ChatBinding]::HiddenParked($handle)) {
                Stop-LinkCheck '独立聊天随主窗口一起隐藏，没有提供画面和控件。请在这个会话上开启「保持托管」。'
            }
            Stop-LinkCheck '独立聊天没有提供可读画面，也无法核对标题、输入框和发送按钮。请重新检测托盘会话。'
        }
        throw '无法再次读取托盘会话控件。请检查草稿或提交结果。'
    }
    Assert-LinkIdentity $Link
    if (-not (Test-LinkLabel $client.Name $Link -Header) -or -not $client.Identity) {
        throw '独立聊天控件的完整标题或会话类型不符，已停止。'
    }
    return [pscustomobject]@{name=$Link.target;identity=$client.Identity;draft=$client.Draft;
        enabled=$client.Enabled;actions=$client;label=$client.Name}
}
function Assert-LinkReady($Link,[switch]$AllowControls) {
    $probe=@{detail=$false}
    foreach ($delay in @(0,320)) {
        if ($delay) { Start-Sleep -Milliseconds $delay }
        foreach ($flags in @(0,2)) {
            [WeChatScreen]::CaptureFlags=$flags
            try { Assert-LinkPage $Link $probe; return }
            catch {
                # A readable but wrong header is never a reason to try a
                # different capture path or a stale full-content frame.
                if ($probe.detail) {throw}
                $failure=$_
                Assert-LinkIdentity $Link
            }
        }
    }
    if (-not $AllowControls -or -not $Link.proof) {throw $failure}
    $first=Get-LinkControls $Link -Checking
    Start-Sleep -Milliseconds 100
    $next=Get-LinkControls $Link -Checking
    if ($first.identity -cne $next.identity -or $first.label -cne $next.label) {
        throw '核对过程中独立聊天控件发生变化，已停止。'
    }
    return $next
}
function Read-LinkEvent($Watch) {
    $event=@{id=$Watch.id;target=$link.target;kind=$link.kind;independent=$true;info='独立聊天可读，等待新文字'}
    $first=Get-Incoming
    # A contact's message must be a left-aligned white text bubble. Never infer
    # direction from a notification, list preview or merely a changing screen.
    if (-not $first) {
        $event.seen=Get-ReplyHash ([Text.Encoding]::UTF8.GetBytes($link.ticket+'|no-incoming'))
        return $event
    }
    $event.seen=Get-ReplyHash ([Text.Encoding]::UTF8.GetBytes($link.ticket+'|'+$first.key))
    if (-not $Watch.seen -or $event.seen -ceq $Watch.seen -or $Watch.cooling) {return $event}
    Start-Sleep -Milliseconds 180
    Assert-LinkPage $link
    $last=Get-Incoming
    Assert-LinkIdentity $link
    if (-not $last -or $last.key -cne $first.key -or $last.text -cne $first.text) {
        throw '收到的消息正在变化，本轮未回复。'
    }
    $event.incoming=$true
    $event.incomingKey=$last.key
    $event.text=$last.text
    $event.info='已核对独立聊天的新文字'
    return $event
}
function Use-ChatLink($Request,$Watch=$null) {
    $link=$Request.link
    $controlSource=@{}
    $op=if ($Request.mode -eq 'link') { $Request.operation } else { 'work' }
    if ($link.kind -notin @('friend','group') -or ($op -ne 'preview' -and $link.ticket -cnotmatch '^[a-f0-9]{32}$') -or
            [string]::IsNullOrWhiteSpace($link.target) -or $link.target -match '…|\.\.\.|[\x00-\x1f]' -or
            $link.target -cin @('微信','WeChat','Weixin')) {throw '无效的独立会话信息。'}
    if ($op -in @('preview','find')) {
        $partial=$op -eq 'preview' -and ($link.target -creplace '[^\p{L}\p{N}]','').Length -ge 2
        $found=@(foreach ($ownerId in $owners) {
            foreach ($candidate in [WeChatScreen]::VisibleWindows($ownerId)) {
                if (-not (Test-SingleClass $candidate)) {continue}
                $native=[ChatBinding]::CleanName([ChatBinding]::Title($candidate))
                if ($native -in @('微信','WeChat','Weixin') -or $native -match '…|\.\.\.|[\x00-\x1f]') {continue}
                $full=if ($link.kind -eq 'group') {$native -creplace '\s*[(（]\s*\d+\s*[)）]$',''} else {$native}
                if ($full -ceq $link.target -or ($partial -and $full.Contains([string]$link.target))) {
                    @{process=$ownerId;hwnd=$candidate.ToInt64();full=$full}
                }
            }
        })
        $exact=@($found | Where-Object { $_.full -ceq $link.target })
        if ($exact.Count) { $found=$exact }
        if ($found.Count -gt 1) {throw '有多个独立窗口与输入相符。请补全名称，重名时请先设置唯一备注。'}
        if (-not $found.Count) {throw '未找到匹配的独立聊天。首次设置请打开微信，双击左侧目标会话，再切回助手核对。'}
        $link.target=$found[0].full
        $found[0].Remove('full')
        $link | Add-Member -NotePropertyMembers $found[0]
    }
    $handle=[IntPtr]$link.hwnd
    if ($op -eq 'forget') {
        if (Test-LinkOwner $link) {throw '该窗口仍由助手托管，请用「找回窗口」移回桌面。'}
        '原独立窗口已失效。'
        return
    }
    if ($link.onsite -and $op -eq 'park') {throw '请先解除原位绑定，再单独设置托盘托管。'}
    if ($link.onsite -and $op -in @('recover','release')) {
        # An in-place link never changes the user's layout, even on release.
        if (Test-LinkOwner $link) { [ChatBinding]::Forget($handle,$link.ticket) }
        '已解除独立窗口绑定，未移动窗口。'
        return
    }
    if ($op -eq 'recover') {
        if (-not (Test-LinkOwner $link)) {
            throw '原独立窗口已失效，窗口身份已改变。请在「托盘会话」中清理失效绑定。'
        }
        if (-not (Test-SingleClass $handle) -or -not (Test-LinkLabel ([ChatBinding]::Title($handle)) $link)) {
            throw '独立窗口身份已改变，未移动任何窗口。请确认窗口名称及类型。'
        }
        if (-not [ChatBinding]::Recover($handle,$link.ticket,$link.x,$link.y,$link.bits)) {
            throw '未能确认独立窗口已回到桌面，已保留绑定。请检查窗口是否已最小化或最大化。'
        }
        [ChatBinding]::Forget($handle,$link.ticket)
        '已找回独立窗口并解除托管。'
        return
    }
    if ($op -eq 'release') {
        if (Test-LinkOwner $link) {
            if (-not [ChatBinding]::Layout($handle,$link.ticket,$true,$link.x,$link.y,$link.bits,$link.onScreen)) {
                throw '独立聊天未能还原，绑定已保留。'
            }
            [ChatBinding]::Forget($handle,$link.ticket)
        }
        '已解除独立聊天绑定。'
        return
    }
    if ($op -in @('find','preview')) {
        if (-not [ChatBinding]::Normal($handle) -or -not [WeChatScreen]::Background($handle,$link.process)) {
            throw '请将独立聊天调为普通窗口，取消置顶并切回助手再绑定。'
        }
    }
    if ($op -notin @('find','preview') -and -not (Test-LinkOwner $link)) {throw '原独立聊天已失效，请解除并重新绑定。'}
    $windows=@(@{Id=$link.process})
    $rect=[WeChatScreen+RECT]::new()
    $scale=[WeChatScreen]::GetDpiForWindow($handle)/96.0
    if ($scale -le 0 -or -not [WeChatScreen]::FrameRect($handle,[ref]$rect) -or
        -not [WeChatScreen]::BindPassive($handle,$link.process)) {
        if ([WeChatScreen]::GetForegroundWindow() -eq [IntPtr]::Zero) {
            Stop-LinkCheck 'Windows 暂无活动窗口。请保持电脑解锁，切回任意其他应用。'
        }
        Stop-LinkCheck '正在使用微信或窗口已变化，已暂停。'
    }
    $width=[int](($rect.Right-$rect.Left)/$scale)
    $height=[int](($rect.Bottom-$rect.Top)/$scale)
    $requireParked=-not $link.onsite -and $op -notin @('find','park')
    if ($width -lt 480 -or $height -lt 540) {throw '请把独立聊天窗口拉大到至少 480 × 540。'}
    if ($op -in @('preview','review')) {
        if ($op -eq 'review') { Assert-LinkIdentity $link }
        # No cookie, layout change, input or main window probe on preview.
        foreach ($flags in @(0,2)) {
            $frame=$null
            try {
                Assert-Background
                [WeChatScreen]::CaptureFlags=$flags
                $frame=Get-PageFrame
                if (-not [WeChatScreen]::HasDetail($frame)) {throw '独立窗口没有提供可用画面。'}
                $view=Get-LinkHeader $link $frame -Preview
                if ($op -eq 'review') {
                    $null=Get-LinkButton $frame
                    Assert-LinkIdentity $link
                }
                Assert-Background
                if (-not (Test-LinkLabel ([ChatBinding]::Title($handle)) $link)) {throw '标题已变化，请重新核对。'}
                return $view | ConvertTo-Json -Compress
            } catch { if ($flags -eq 2) {throw} }
            finally { if ($frame) {$frame.Dispose()} }
        }
    }
    if ($op -eq 'find') {
        if (-not [ChatBinding]::Mark($handle,$link.ticket)) {throw 'Windows 未允许绑定独立窗口。请检查两个应用是否以相同权限运行。'}
        try {
            Assert-LinkReady $link
            if ((Test-SendButton) -or (Read-LocalDraft)) {throw '请先处理独立窗口里的已有草稿。'}
        } catch { [ChatBinding]::Forget($handle,$link.ticket); throw }
        $found[0].x=$rect.Left
        $found[0].y=$rect.Top
        $found[0].bits=[ChatBinding]::Bits($handle)
        $found[0].onScreen=-not [ChatBinding]::Offscreen($handle)
        return $found[0] | ConvertTo-Json -Compress
    }
    if ($op -eq 'work' -and ($Request.target -cne $link.target -or $Request.titleKey -or $Request.mention -or
        ($Request.autoKind -and $Request.autoKind -cne $link.kind))) { throw '独立会话身份或任务类型不符。' }
    if (-not $link.onsite -and $op -in @('inspect','work') -and $link.keep -is [bool] -and $link.keep -and
        $link.proof -cmatch '^[a-f0-9]{64}$' -and [ChatBinding]::HiddenParked($handle)) {
        Assert-LinkIdentity $link
        if (-not [ChatBinding]::ResumeParked($handle,$link.ticket)) {
            Stop-LinkCheck '无法在屏幕外恢复独立聊天，已停止。请检查窗口是否仍在托管位置。'
        }
        Start-Sleep -Milliseconds 450
        if (-not [WeChatScreen]::BindPassive($handle,$link.process) -or -not [ChatBinding]::Parked($handle)) {
            Stop-LinkCheck '独立聊天在托盘中未能保持可用，未写入消息。'
        }
        Assert-LinkIdentity $link
    }
    $controls=Assert-LinkReady $link -AllowControls:$requireParked
    if ($op -eq 'park') {
        if ((Test-SendButton) -or (Read-LocalDraft)) {throw '独立窗口中已有草稿，未移出屏幕。'}
        Assert-LinkIdentity $link
        if (-not [ChatBinding]::Layout($handle,$link.ticket,$false,$link.x,$link.y,$link.bits,$link.onScreen)) {
            throw '无法移出显示区域并移除任务栏按钮。请点击「找回窗口」。'
        }
        Start-Sleep -Milliseconds 650
        if (-not [ChatBinding]::Parked($handle) -or -not [WeChatScreen]::FrameRect($handle,[ref]$rect) -or
            -not [WeChatScreen]::BindPassive($handle,$link.process)) {throw '窗口位置未稳定，已暂停，请重新检查。'}
        $requireParked=$true
        $scale=[WeChatScreen]::GetDpiForWindow($handle)/96.0
        $width=[int](($rect.Right-$rect.Left)/$scale)
        $height=[int](($rect.Bottom-$rect.Top)/$scale)
        $controls=Assert-LinkReady $link -AllowControls
        Start-Sleep -Milliseconds 450
        if (-not $controls) { $controls=Assert-LinkReady $link -AllowControls }
    }
    if ($op -in @('inspect','park')) {
        if ($link.onsite) {return '已核对独立窗口，位置保持不变。请保留这个窗口，切到其他应用后自动检查。'}
        if ($controls) {
            return '仅可发送文字。独立窗口无画面，已核对完整标题、输入框和发送按钮。无法读取新消息，自动回复暂停。'
        }
        return '独立聊天已移出屏幕和任务栏，当前画面可读。请用「试运行」验证新消息。'
    }
    if ($op -ne 'work' -or (-not $requireParked -and -not $link.onsite)) { throw '独立会话身份或任务类型不符。' }
    if ($controls) {
        if ($Request.mode -eq 'inbox' -or $Request.autoKind) {
            Stop-LinkCheck '独立窗口仅能核对发送控件。暂时无法读取新消息，本轮未自动回复。'
        }
        if ($Request.mode -eq 'check') {return '已核对托盘会话的完整标题、输入框和发送按钮。仅支持文字发送，无法读取新消息。'}
        if ($Request.mode -eq 'send') { Invoke-ControlRoute $controls; return }
    }
    switch ($Request.mode) {
        'inbox' {return Read-LinkEvent $Watch}
        'lookup' {return @{target=$link.target;controls=$true;independent=$true} | ConvertTo-Json -Compress}
        'check' {return '已核对独立聊天窗口，未发送。'}
        'send' {Invoke-Background; return}
        default {throw '不支持的托盘操作。'}
    }
}
# Called only after explicit confirmation in the local desktop. The same
# process, HWND and visible chat must survive the minimize transition. A
# diagnostic string, a blank surface or an already hidden window is a failure.
function Confirm-TrayPage($One) {
    $handle=[IntPtr]$One.hwnd
    $windows=@([pscustomobject]@{Id=$One.pid;MainWindowHandle=$handle})
    if (-not [WeChatScreen]::IsWindowVisible($handle) -or
        -not [ChatBinding]::MainWindow($handle,$One.pid) -or
        -not [WeChatScreen]::BindPassive($handle,$One.pid)) {
        throw '微信窗口已隐藏或正在使用，已停止。不会自动打开微信。'
    }
    $ocr=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $ocr) {throw 'Windows 没有可用的 OCR 识别语言。'}
    $rect=[WeChatScreen+RECT]::new()
    $scale=[WeChatScreen]::GetDpiForWindow($handle)/96.0
    if ($scale -le 0 -or -not [WeChatScreen]::FrameRect($handle,[ref]$rect)) {throw '无法核对微信窗口尺寸。'}
    $width=[int](($rect.Right-$rect.Left)/$scale)
    $height=[int](($rect.Bottom-$rect.Top)/$scale)
    if ($width -lt 680 -or $height -lt 600) {throw '微信窗口偏小，请扩大到至少 680×600。'}
    $readable=Test-BackgroundPage
    $result=Test-MinimizedPage $readable -ForTray
    if ($result -isnot [bool] -or -not $result) {
        throw ('未隐藏任务栏按钮。'+[string]$result)
    }
    if (-not [WeChatScreen]::Background($handle,$One.pid) -or -not [ChatBinding]::MainWindow($handle,$One.pid)) {
        throw '检查时微信窗口发生变化，任务栏按钮未隐藏。'
    }
}

function Invoke-MainTray {
    if (-not $request.background -or $request.ticket -cnotmatch '^[a-f0-9]{32}$') {throw '任务栏操作无效。'}
    if ($request.operation -eq 'restore') {
        if (-not [ChatBinding]::MainButton([IntPtr]$request.hwnd,$request.pid,$request.ticket,$false)) {
            throw '未能恢复微信的任务栏按钮，请重试。'
        }
        '已结束托盘驻留。'
        return
    }
    if ($request.operation -notin @('park','verifiedPark')) {throw '任务栏操作无效。'}
    $found=@(foreach ($ownerId in @(Get-LinkOwners)) {
        foreach ($candidate in [WeChatScreen]::VisibleWindows($ownerId)) {
            if ([ChatBinding]::MainWindow($candidate,$ownerId)) {
                @{pid=$ownerId;hwnd=$candidate.ToInt64()}
            }
        }
    })
    if ($found.Count -gt 1) {throw '找到多个微信主窗口，未更改任务栏。'}
    if (-not $found.Count) {
        if ($request.operation -eq 'verifiedPark') {throw '未找到已打开的微信主窗口。若已点 ×，可先从右下角打开微信，看到聊天页后切回助手再自检。助手不会自动唤起微信。'}
        throw '未找到任务栏中的微信主窗口。若已点 ×，请从右下角打开微信，点「—」最小化后再收进托盘。'
    }
    $one=$found[0]
    if ($request.operation -eq 'verifiedPark') { Confirm-TrayPage $one }
    if (-not [WeChatScreen]::IsIconic([IntPtr]$one.hwnd)) {throw '请先点微信右上角的「—」最小化，再点「收进托盘」。'}
    if (-not [ChatBinding]::MainButton([IntPtr]$one.hwnd,$one.pid,$request.ticket,$true)) {
        throw '微信窗口状态已改变或 Windows 未允许隐藏任务栏按钮，原窗口保持不变。'
    }
    $one | ConvertTo-Json -Compress
}

function Invoke-LinkCommand {
    $owners=@(Get-LinkOwners)
    if ($request.mode -eq 'inbox' -and $request.linkedInbox) {
        $items=@()
        foreach ($watch in $request.watches) {
            try {
                if ($watch.kind -cne $watch.link.kind) {throw '聊天类型不符。'}
                $items+=Use-ChatLink @{mode='inbox';target=$watch.target;link=$watch.link;background=$true} $watch
            } catch {
                $items+=@{id=$watch.id;info=$_.Exception.Message;transient=($_.Exception.Data['linkCheckPaused'] -eq $true)}
            }
        }
        @{items=$items} | ConvertTo-Json -Depth 4 -Compress
        return
    }
    try { Use-ChatLink $request }
    catch {
        if ($request.mode -eq 'send' -and -not $script:sendAttempted -and $_.Exception.Data['linkCheckPaused']) {
            $_.Exception.Message
            exit 2
        }
        throw
    }
}
