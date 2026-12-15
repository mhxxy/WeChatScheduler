$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Drawing, System.Windows.Forms, System.Runtime.WindowsRuntime
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WeChatScreen {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] public struct LASTINPUTINFO { public uint Size, Time; }
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref POINT p);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
    public static bool Background(IntPtr h, uint pid) {
        uint owner, active;
        GetWindowThreadProcessId(h, out owner);
        GetWindowThreadProcessId(GetForegroundWindow(), out active);
        return owner == pid && active != 0 && active != pid && IsWindowVisible(h) && !IsIconic(h);
    }
    public static bool LocalClick(IntPtr h, uint pid, int screenX, int screenY) {
        POINT origin = new POINT();
        RECT bounds;
        if (!Background(h,pid) || !ClientToScreen(h,ref origin) || !GetWindowRect(h,out bounds) ||
            screenX < origin.X || screenY < origin.Y || screenX >= bounds.Right || screenY >= bounds.Bottom) return false;
        IntPtr point = new IntPtr(((screenY-origin.Y)<<16) | (screenX-origin.X));
        return PostMessage(h,0x200,IntPtr.Zero,point) && PostMessage(h,0x201,new IntPtr(1),point)
            && PostMessage(h,0x202,IntPtr.Zero,point);
    }
    public static bool LocalTyping(IntPtr h, uint pid, bool begin) {
        return Background(h,pid) && PostMessage(h,begin ? 7 : 8,IntPtr.Zero,IntPtr.Zero);
    }
    public static bool LocalText(IntPtr h, uint pid, string text) {
        foreach(char c in text) {
            if (c < 32 || !Background(h,pid) || !PostMessage(h,0x102,new IntPtr(c),new IntPtr(1))) return false;
        }
        return true;
    }
    public static bool GreenButton(System.Drawing.Bitmap frame, double scale) {
        int green=0, white=0;
        for (int x=frame.Width-(int)(84*scale);x<frame.Width-(int)(36*scale);x++)
            for (int y=frame.Height-(int)(52*scale);y<frame.Height-(int)(34*scale);y++) {
                var c=frame.GetPixel(x,y);
                if (c.G>115 && c.G>c.R+65 && c.G>c.B+25) green++;
                if (c.R>210 && c.G>210 && c.B>210) white++;
            }
        return green>350*scale*scale && white>10*scale*scale;
    }
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out RECT rect);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr device, uint flags);
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT point);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr window, uint flags);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    private delegate bool WindowCallback(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr data);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr window, System.Text.StringBuilder text, int length);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr window, System.Text.StringBuilder text, int length);
    public static IntPtr[] TrayWindows(uint process) {
        var windows = new System.Collections.Generic.List<IntPtr>();
        EnumWindows(delegate(IntPtr w, IntPtr data) {
            uint owner;
            GetWindowThreadProcessId(w, out owner);
            if (owner != process || IsWindowVisible(w)) return true;
            var name = new System.Text.StringBuilder(128);
            GetClassName(w, name, 128);
            if (!name.ToString().EndsWith("QWindowIcon")) return true;
            var title = new System.Text.StringBuilder(128);
            GetWindowText(w, title, 128);
            string t = title.ToString();
            if (t != "微信" && t != "Weixin" && t != "WeChat") return true;
            RECT r = new RECT();
            double scale = GetDpiForWindow(w) / 96.0;
            if (scale > 0 && GetWindowRect(w, out r) && r.Right-r.Left >= 540*scale && r.Bottom-r.Top >= 480*scale)
                windows.Add(w);
            return true;
        }, IntPtr.Zero);
        return windows.ToArray();
    }
    public static IntPtr[] VisibleWindows(uint process) {
        var windows = new System.Collections.Generic.List<IntPtr>();
        EnumWindows(delegate(IntPtr candidate, IntPtr data) {
            uint owner;
            GetWindowThreadProcessId(candidate, out owner);
            if (owner == process && IsWindowVisible(candidate)) windows.Add(candidate);
            return true;
        }, IntPtr.Zero);
        return windows.ToArray();
    }
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern bool GetLastInputInfo(ref LASTINPUTINFO info);
    [DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, int x, int y, uint data, UIntPtr extra);
    [DllImport("user32.dll")] public static extern uint SendInput(uint n, INPUT[] inputs, int size);
    [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint Type; public Payload Data; }
    [StructLayout(LayoutKind.Explicit)] public struct Payload {
        [FieldOffset(0)] public MOUSEINPUT Mouse;
        [FieldOffset(0)] public KEYBDINPUT Keyboard;
    }
    [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT {
        public int X, Y; public uint Data, Flags, Time; public UIntPtr Extra;
    }
    [StructLayout(LayoutKind.Sequential)] public struct KEYBDINPUT {
        public ushort Vk, Scan; public uint Flags, Time; public UIntPtr Extra;
    }
    public static uint IdleMilliseconds() {
        LASTINPUTINFO info = new LASTINPUTINFO { Size = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO)) };
        return GetLastInputInfo(ref info) ? unchecked((uint)Environment.TickCount - info.Time) : 0;
    }
    public static bool SearchFocused(System.Drawing.Bitmap bitmap) {
        int green = 0;
        for (int y = 0; y < bitmap.Height; y++) {
            for (int x = 0; x < bitmap.Width; x++) {
                var p = bitmap.GetPixel(x, y);
                if (p.G > p.R + 35 && p.G > p.B + 7) green++;
            }
        }
        return green > bitmap.Width;
    }
    private static bool BubbleGreen(System.Drawing.Color color) {
        return color.G > 180 && color.G > color.R + 42 && color.G > color.B + 30;
    }
    private static bool BubbleRow(System.Drawing.Bitmap frame, int right, int y, double scale) {
        int green = 0;
        for (int x = right - (int)(12 * scale); x < right + (int)(13 * scale); x++) {
            if (BubbleGreen(frame.GetPixel(x, y)) && ++green >= 4) return true;
        }
        return false;
    }
    public static System.Drawing.Rectangle LastBubble(System.Drawing.Bitmap frame, double scale) {
        // Find the last outgoing bubble beside the sender's avatar, above the composer.
        int right = frame.Width - (int)(100 * scale);
        int stop = frame.Height - (int)(275 * scale);
        int bottom = frame.Height - (int)(168 * scale);
        while (bottom > stop && !BubbleRow(frame, right, bottom, scale)) bottom--;
        if (bottom <= stop) return System.Drawing.Rectangle.Empty;
        int top = bottom;
        while (top > stop && BubbleRow(frame, right, top - 1, scale)) top--;
        if (bottom - top < 21 * scale) return System.Drawing.Rectangle.Empty;
        int left = right;
        int y = bottom - (int)(4 * scale);
        while (left > 250 * scale && BubbleGreen(frame.GetPixel(left - 1, y))) left--;
        if (right - left < 10 * scale) return System.Drawing.Rectangle.Empty;
        int red = 0;
        for (int i = Math.Max(0, left - (int)(40 * scale)); i < left; i++) {
            for (int j = top; j <= bottom; j++) {
                var color = frame.GetPixel(i, j);
                if (color.R > 200 && color.G < 115 && color.B < 115) red++;
            }
        }
        if (red > 15) throw new InvalidOperationException("微信消息旁出现红色失败标记，请在聊天中核对。");
        return System.Drawing.Rectangle.FromLTRB(left, top, right + (int)(21 * scale), bottom + 1);
    }
    public static bool TypeText(string text) {
        INPUT[] inputs = new INPUT[text.Length * 2];
        for (int i = 0; i < text.Length; i++) {
            inputs[2*i].Type = 1;
            inputs[2*i].Data.Keyboard.Scan = text[i];
            inputs[2*i].Data.Keyboard.Flags = 4;
            inputs[2*i+1] = inputs[2*i];
            inputs[2*i+1].Data.Keyboard.Flags |= 2;
        }
        return SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(INPUT))) == inputs.Length;
    }
}
'@

$null = [WeChatScreen]::SetProcessDPIAware()
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-WinRT($Operation, [type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}

function Read-ImageText([System.Drawing.Bitmap]$Bitmap) {
    $memory = [System.IO.MemoryStream]::new()
    try {
        $Bitmap.Save($memory, [System.Drawing.Imaging.ImageFormat]::Png)
        $memory.Position = 0
        $random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
        $decoder = Wait-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($random)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $software = Wait-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try { Wait-WinRT ($ocr.RecognizeAsync($software)) ([Windows.Media.Ocr.OcrResult]) }
        finally { $software.Dispose() }
    } finally { $memory.Dispose() }
}

function Assert-Foreground {
    $foreground = [WeChatScreen]::GetForegroundWindow()
    if ($foreground -ne $handle -and [WeChatScreen]::GetAncestor($foreground, 3) -ne $handle) {
        throw '微信主窗口不在前台。'
    }
}

function Click-Point([int]$X, [int]$Y, [switch]$AllowSearchPopup, [IntPtr]$ExpectedWindow = [IntPtr]::Zero) {
    Assert-Foreground
    $point = [WeChatScreen+POINT]::new()
    $point.X = $rect.Left + [int]($X * $scale)
    $point.Y = $rect.Top + [int]($Y * $scale)
    $atPoint = [WeChatScreen]::WindowFromPoint($point)
    if ($ExpectedWindow -ne [IntPtr]::Zero -and [WeChatScreen]::GetAncestor($atPoint, 2) -ne $ExpectedWindow) {
        throw '微信群成员候选列表已关闭或被遮挡。'
    }
    $pointProcess = [uint32]0
    $null = [WeChatScreen]::GetWindowThreadProcessId($atPoint, [ref]$pointProcess)
    if ([WeChatScreen]::GetAncestor($atPoint, 2) -ne $handle -and
        [WeChatScreen]::GetAncestor($atPoint, 3) -ne $handle -and
        -not (($AllowSearchPopup -or $ExpectedWindow -ne [IntPtr]::Zero) -and $pointProcess -eq [uint32]$windows[0].Id)) {
        throw '目标位置被其他窗口遮挡。'
    }
    if (-not [WeChatScreen]::SetCursorPos($point.X, $point.Y)) { throw '当前桌面不可交互。' }
    [WeChatScreen]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
    [WeChatScreen]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
}

function Read-Zone([int]$X, [int]$Y, [int]$Width, [int]$Height, [switch]$OnScreen,
                   [int]$Zoom = 2, [double]$Gain = 3.2, [double]$Bias = -2.0) {
    $pixelWidth = [int]($Width * $scale)
    $pixelHeight = [int]($Height * $scale)
    $source = [System.Drawing.Bitmap]::new(($rect.Right - $rect.Left), ($rect.Bottom - $rect.Top))
    $bitmap = [System.Drawing.Bitmap]::new($Width * $Zoom, $Height * $Zoom)
    $capture = [System.Drawing.Graphics]::FromImage($source)
    $resize = [System.Drawing.Graphics]::FromImage($bitmap)
    $contrast = [System.Drawing.Imaging.ImageAttributes]::new()
    try {
        $captured = $false
        if (-not $OnScreen) {
            $device = $capture.GetHdc()
            try { $captured = [WeChatScreen]::PrintWindow($handle, $device, 2) }
            finally { $capture.ReleaseHdc($device) }
        }
        if (-not $captured) {
            if ($request.background) { throw '微信窗口无法在后台读取。' }
            Assert-Foreground
            $capture.CopyFromScreen($rect.Left, $rect.Top, 0, 0, $source.Size)
        }
        $resize.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $area = [System.Drawing.Rectangle]::new([int]($X * $scale), [int]($Y * $scale), $pixelWidth, $pixelHeight)
        $destination = [System.Drawing.Rectangle]::new(0, 0, $bitmap.Width, $bitmap.Height)
        $matrix = [System.Drawing.Imaging.ColorMatrix]::new()
        $matrix.Matrix00 = $matrix.Matrix11 = $matrix.Matrix22 = $Gain
        $matrix.Matrix40 = $matrix.Matrix41 = $matrix.Matrix42 = $Bias
        $contrast.SetColorMatrix($matrix)
        $resize.DrawImage($source, $destination, $area.X, $area.Y, $area.Width, $area.Height,
                          [System.Drawing.GraphicsUnit]::Pixel, $contrast)
        $result = Read-ImageText $bitmap
        foreach ($line in $result.Lines) {
            $first = $line.Words | Select-Object -First 1
            if ($null -ne $first) {
                [pscustomobject]@{
                    Text = $line.Text -creplace '(?<=[\p{IsCJKUnifiedIdeographs}])\s+(?=[\p{IsCJKUnifiedIdeographs}])', ''
                    X = $X + [int]($first.BoundingRect.X / $Zoom + 3)
                    Y = $Y + [int](($first.BoundingRect.Y + $first.BoundingRect.Height / 2) / $Zoom)
                }
            }
        }
    } finally { $contrast.Dispose(); $resize.Dispose(); $capture.Dispose(); $bitmap.Dispose(); $source.Dispose() }
}

function Confirm-Chat([string]$Target) {
    $titleRegex = '^' + [regex]::Escape($Target) + '(?:\s*[(（]\d+[)）])?$'
    $header = @(Read-Zone 250 33 ([Math]::Min(340, $width - 255)) 45 | Where-Object { $_.Text -cmatch $titleRegex })
    if ($header.Count -ne 1) { throw '未能通过微信聊天标题精确核对收件人。' }
}

function Get-OutgoingBubble {
    $frame = [System.Drawing.Bitmap]::new(($rect.Right - $rect.Left), ($rect.Bottom - $rect.Top))
    $graphics = [System.Drawing.Graphics]::FromImage($frame)
    try {
        $device = $graphics.GetHdc()
        try { $ok = [WeChatScreen]::PrintWindow($handle, $device, 2) }
        finally { $graphics.ReleaseHdc($device) }
        if (-not $ok) { return }
        $bubble = [WeChatScreen]::LastBubble($frame, $scale)
        if ($bubble.IsEmpty) { return }
        $textImage = [System.Drawing.Bitmap]::new($bubble.Width * 3, $bubble.Height * 3)
        $paint = [System.Drawing.Graphics]::FromImage($textImage)
        try {
            $paint.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
            $paint.DrawImage($frame, [System.Drawing.Rectangle]::new(0, 0, $textImage.Width, $textImage.Height),
                             $bubble, [System.Drawing.GraphicsUnit]::Pixel)
            $result = Read-ImageText $textImage
            return ($result.Text -replace '\s', '')
        } finally { $paint.Dispose(); $textImage.Dispose() }
    } finally { $graphics.Dispose(); $frame.Dispose() }
}

function Test-SearchFocus {
    Assert-Foreground
    $box = [System.Drawing.Bitmap]::new([int](145 * $scale), [int](42 * $scale))
    $graphics = [System.Drawing.Graphics]::FromImage($box)
    try {
        $graphics.CopyFromScreen(($rect.Left + [int](65 * $scale)), ($rect.Top + [int](37 * $scale)), 0, 0, $box.Size)
        [WeChatScreen]::SearchFocused($box)
    } finally {
        $graphics.Dispose()
        $box.Dispose()
    }
}

function Find-SearchResult([string]$Target, [switch]$GroupOnly) {
    $category = ''
    $categories = @('联系人', '聯絡人', 'Contacts', '群聊', '群組', 'Groups', '功能', 'Features',
                    '搜索网络结果', '搜尋網路結果', 'Search the web', '聊天记录', '聊天記錄', 'Chat History',
                    '公众号', '公眾號', '服务号', '最近在搜', '最近使用', '最常使用')
    $recipientCategories = @('群聊', '群組', 'Groups')
    if (-not $GroupOnly) { $recipientCategories += @('联系人', '聯絡人', 'Contacts', '最常使用') }
    if ($Target -cin @('文件传输助手', '檔案傳輸助手', 'File Transfer')) {
        if ($GroupOnly) { return }
        $recipientCategories = @('功能', 'Features', '最常使用')
    }
    # Separate the category column and the names so OCR doesn't merge avatars with text.
    $listHeight = [Math]::Min(720, $height - 85)
    $labels = @(Read-Zone 80 76 306 $listHeight -OnScreen | Where-Object { $_.X -lt 122 })
    $firstLabel = @($labels | Where-Object { $_.Y -lt 106 -and $_.Text -cin $categories })
    if ($firstLabel.Count -eq 0) {
        $firstLabel = @(Read-Zone 83 76 142 26 -OnScreen | Where-Object { $_.Text -cin $categories })
    }
    if ($firstLabel.Count -eq 0) {
        # Small, light-grey category text needs more pixels than the names underneath.
        $firstLabel = @(Read-Zone 87 74 93 32 -OnScreen -Zoom 5 -Gain 2.5 -Bias -1.275 |
            Where-Object { $_.Text -cin $categories })
    }
    if ($firstLabel.Count -eq 0) {
        $firstLabel = @(Read-Zone 87 74 93 32 -OnScreen -Zoom 3 -Gain 4 -Bias -2.7 |
            Where-Object { $_.Text -cin $categories })
    }
    if ($firstLabel.Count -eq 1) { $labels += $firstLabel }
    $names = @(Read-Zone 132 76 246 $listHeight -OnScreen)
    if ($Target -cin @('文件传输助手', '檔案傳輸助手', 'File Transfer') -and
        $firstLabel.Count -eq 1 -and $firstLabel[0].Text -cin @('功能', 'Features')) {
        $names = @(Read-Zone 127 76 251 85 -OnScreen)
    }
    $lines = @(($labels + $names) | Sort-Object Y)
    foreach ($line in $lines) {
        if ($line.X -lt 122) {
            if ($line.Text -cin $categories) { $category = $line.Text }
            elseif ($line.Y -gt 106) { $category = '' }
        } elseif ($category -cin $recipientCategories -and $line.X -ge 127 -and $line.Text -ceq $Target) {
            # Frequent results can mix different item types. Require a second read of the top row.
            if ($category -eq '最常使用') {
                if (@($names | Where-Object { $_.Text -ceq $Target }).Count -gt 1) {
                    throw '找到多个同名结果，请先设置唯一备注或群名。'
                }
                if ($line.Y -lt 111 -or $line.Y -gt 161) { continue }
                $confirmed = @(Read-Zone 127 76 251 85 -OnScreen |
                    Where-Object { $_.Text -ceq $Target -and [Math]::Abs($_.Y - $line.Y) -lt 12 })
                if ($confirmed.Count -ne 1) { continue }
            }
            $line
        }
    }
}

function Test-SearchEmpty {
    $placeholder = @(Read-Zone 67 37 136 38 -OnScreen |
        Where-Object { $_.Text -cmatch '^(?:[QO〇○]\s*)?(?:搜索|搜尋|Search)$' })
    return ($placeholder.Count -eq 1)
}

function Select-ChatResult([string]$Target, [switch]$GroupOnly) {
    for ($pass = 0; $pass -lt 2; $pass++) {
        Click-Point 128 57
        Start-Sleep -Milliseconds 450
        if (-not (Test-SearchFocus)) { throw '微信搜索框未获得焦点，请关闭遮挡窗口后重试。' }
        Assert-Foreground
        if (-not [WeChatScreen]::TypeText($Target)) { throw '无法填写微信搜索框。' }
        Start-Sleep -Milliseconds 800
        for ($attempt = 0; $attempt -lt 3; $attempt++) {
            $results = @(Find-SearchResult $Target -GroupOnly:$GroupOnly)
            if ($results.Count -gt 0) { break }
            Start-Sleep -Milliseconds 350
        }
        if ($results.Count -eq 1) {
            if (-not (Test-SearchFocus)) { throw '微信搜索结果已关闭，请重新核对。' }
            Click-Point $results[0].X $results[0].Y -AllowSearchPopup
            return
        }
        $empty = $results.Count -eq 0 -and $Target -cnotin @('搜索','搜尋','Search') -and (Test-SearchEmpty)
        if (Test-SearchFocus) { [System.Windows.Forms.SendKeys]::SendWait('{ESC}') }
        if ($results.Count -gt 1) { throw '找到多个同名会话，请先设置唯一备注或群名。' }
        if (-not $empty) {
            throw '未能在微信搜索结果中核对会话。请确认聊天顶部的完整名称，再点「核对会话」。'
        }
        # Only retry an empty search. This path never writes the message or presses Send.
        Start-Sleep -Milliseconds 450
        if (-not (Test-SearchEmpty)) { break }
    }
    throw '微信搜索框没有接收到名称，请回到聊天页并关闭搜索后重试。'
}

function Get-MentionPanel($PreviousWindows) {
    $root = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::AutomationIdProperty, 'MentionPopover')
    $panels = @($root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition) |
        Where-Object { -not $_.Current.IsOffscreen })
    if ($panels.Count -gt 1) { throw '检测到多个群成员选择框。' }
    if ($panels.Count -eq 1) {
        $bounds = $panels[0].Current.BoundingRectangle
        return [pscustomobject]@{
            Left = $bounds.Left; Top = $bounds.Top; Right = $bounds.Right; Bottom = $bounds.Bottom
            Window = [IntPtr]::Zero; Element = $panels[0]
        }
    }
    # Some Weixin accounts expose only the native Qt popup, without accessibility nodes.
    foreach ($candidate in [WeChatScreen]::VisibleWindows($windows[0].Id)) {
        if ($candidate -in $PreviousWindows) { continue }
        $bounds = [WeChatScreen+RECT]::new()
        if (-not [WeChatScreen]::GetWindowRect($candidate, [ref]$bounds)) { continue }
        $left = ($bounds.Left - $rect.Left) / $scale
        $bottom = ($bounds.Bottom - $rect.Top) / $scale
        $panelWidth = ($bounds.Right - $bounds.Left) / $scale
        $panelHeight = ($bounds.Bottom - $bounds.Top) / $scale
        if ($left -lt 210 -or $left -gt 430 -or $bottom -lt $composeY - 110 -or
            $bottom -gt $composeY + 120 -or $panelWidth -lt 90 -or $panelWidth -gt 550 -or
            $panelHeight -lt 25 -or $panelHeight -gt 600) { continue }
        [pscustomobject]@{
            Left = $bounds.Left; Top = $bounds.Top; Right = $bounds.Right; Bottom = $bounds.Bottom
            Window = $candidate; Element = $null
        }
    }
}

function Get-MentionCandidate($Panel, [string]$Member) {
    if ($null -ne $Panel.Element) {
        $itemType = [System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::ListItem)
        $items = $Panel.Element.FindAll([System.Windows.Automation.TreeScope]::Descendants, $itemType)
        if ($items.Count -gt 0) {
            $exact = @($items | Where-Object { $_.Current.Name -ceq $Member })
            if ($exact.Count -ne 1 -or $exact[0].Current.IsOffscreen) { throw '群昵称未唯一匹配可见成员。' }
            $point = $exact[0].GetClickablePoint()
            return [pscustomobject]@{
                X = [int](($point.X - $rect.Left) / $scale)
                Y = [int](($point.Y - $rect.Top) / $scale)
            }
        }
    }
    $x = [int](($Panel.Left - $rect.Left) / $scale)
    $y = [int](($Panel.Top - $rect.Top) / $scale)
    $w = [int](($Panel.Right - $Panel.Left) / $scale)
    $h = [int](($Panel.Bottom - $Panel.Top) / $scale)
    if ($x -lt 0 -or $y -lt 0 -or $x + $w -gt $width -or $y + $h -gt $height -or $w -lt 65 -or $h -lt 20) {
        throw '请将微信群成员候选列表完整显示在窗口内。'
    }
    if ($request.background -and $Panel.Window -ne [IntPtr]::Zero) {
        $rows = @(Read-LocalPanel $Panel.Window $w $h)
        foreach ($row in $rows) { $row.X += $x; $row.Y += $y }
    } else {
        $rows = @(Read-Zone ($x + 36) $y ($w - 38) $h -OnScreen:(-not $request.background))
    }
    if ($rows.Count -ne 1 -or $rows[0].Text -cne $Member -or $h -gt 100) {
        throw '未能核对唯一的群成员，请检查群昵称和同名成员。'
    }
    return $rows[0]
}

function Select-GroupMember([string]$Member) {
    $previous = [WeChatScreen]::VisibleWindows($windows[0].Id)
    Assert-Foreground
    if (-not [WeChatScreen]::TypeText('@')) { throw '无法打开微信的群成员列表。' }
    Start-Sleep -Milliseconds 350
    Assert-Foreground
    $filter = ($Member -split '\s+')[0]
    if (-not [WeChatScreen]::TypeText($filter)) { throw '无法查找群成员。' }
    Start-Sleep -Milliseconds 500
    $panels = @(Get-MentionPanel $previous)
    if ($panels.Count -ne 1) { throw '未确认微信的 @ 群成员列表，请检查群聊与昵称。' }
    $panel = $panels[0]
    $candidate = Get-MentionCandidate $panel $Member
    Click-Point $candidate.X $candidate.Y -ExpectedWindow $panel.Window
    Start-Sleep -Milliseconds 350
    if (@(Get-MentionPanel $previous).Count -ne 0) { throw '微信尚未确认成员选择。' }
    $prefix = Read-Composer $request.target $composeY
    if ($prefix -cnotmatch ('^@' + [regex]::Escape($Member) + '[ \u00a0\u2000-\u200a\u3000]+$')) {
        throw '微信未插入与所选群成员一致的提醒，请检查群聊草稿。'
    }
    return $prefix
}

function Read-Composer([string]$Target, [int]$Y) {
    Confirm-Chat $Target
    Click-Point 277 ($Y + 24)
    Assert-Foreground
    $clipboard = [System.Windows.Forms.Clipboard]::GetDataObject()
    $sequence = [WeChatScreen]::GetClipboardSequenceNumber()
    try {
        [System.Windows.Forms.SendKeys]::SendWait('^a')
        [System.Windows.Forms.SendKeys]::SendWait('^c')
        Start-Sleep -Milliseconds 175
        if ([WeChatScreen]::GetClipboardSequenceNumber() -eq $sequence) { return '' }
        if (-not [System.Windows.Forms.Clipboard]::ContainsText()) { throw '微信输入区包含非文字内容。' }
        [System.Windows.Forms.Clipboard]::GetText()
    } finally {
        if ([WeChatScreen]::GetClipboardSequenceNumber() -ne $sequence) {
            if ($null -eq $clipboard) { [System.Windows.Forms.Clipboard]::Clear() }
            else { [System.Windows.Forms.Clipboard]::SetDataObject($clipboard, $true, 4, 100) }
        }
        if ([WeChatScreen]::GetForegroundWindow() -eq $handle) {
            [System.Windows.Forms.SendKeys]::SendWait('{END}')
        }
    }
}

$sendAttempted = $false
$minimizeAfter = $false
try {
    $request = [Console]::ReadLine() | ConvertFrom-Json
    $processes = @(Get-Process -Name Weixin -ErrorAction SilentlyContinue)
    $windows = @($processes | Where-Object {
        $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -cin @('微信', 'Weixin', 'WeChat')
    })
    $hidden = @(foreach ($process in $processes) {
        foreach ($hwnd in [WeChatScreen]::TrayWindows($process.Id)) {
            [pscustomobject]@{Id=$process.Id; MainWindowHandle=$hwnd}
        }
    })
    if ($hidden.Count -gt 0) {
        $windows += $hidden
    }
    if ($windows.Count -gt 1) {
        $chatWindows = @($windows | Where-Object {
            $r = [WeChatScreen+RECT]::new()
            $hwnd = [IntPtr]$_.MainWindowHandle
            $dpi = [WeChatScreen]::GetDpiForWindow($hwnd) / 96.0
            [WeChatScreen]::GetWindowRect($hwnd, [ref]$r) -and
                (($r.Right - $r.Left) -ge (540 * $dpi) -or [WeChatScreen]::IsIconic($hwnd))
        })
        if ($chatWindows.Count -eq 1) { $windows = $chatWindows }
        else { '微信打开了多个窗口，请关闭多余登录窗口并只保留一个聊天主窗口。'; exit 2 }
    }
    if ($windows.Count -eq 1 -and $windows[0].MainWindowHandle -in @($hidden | ForEach-Object MainWindowHandle)) {
        if ($request.background -or $request.mode -notin @('open','check','send')) {
            '微信正在运行，聊天窗口已隐藏。请点击「打开微信」恢复原窗口。'
            exit 2
        }
        $null = [WeChatScreen]::ShowWindowAsync([IntPtr]$windows[0].MainWindowHandle, 5)
        Start-Sleep -Milliseconds 400
    }
    if ($request.mode -eq 'open') {
        if ($windows.Count -eq 0) {
            if ($processes.Count -eq 0) { '微信尚未启动。'; exit 6 }
            '微信正在运行，请双击系统托盘里的微信图标打开主窗口。'
            exit 2
        }
        $handle = [IntPtr]$windows[0].MainWindowHandle
        if ([WeChatScreen]::IsIconic($handle)) { $null = [WeChatScreen]::ShowWindowAsync($handle, 9) }
        $null = [WeChatScreen]::SetForegroundWindow($handle)
        '微信已运行，请在原窗口完成登录或查看会话。'
        exit 0
    }
    $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $ocr) { throw 'Windows 没有可用的 OCR 识别语言。' }
    if ($windows.Count -ne 1) {
        if ($processes.Count -eq 0) {
            '电脑版微信未启动。请在「登录与测试」打开微信并登录。'
            exit 2
        }
        '请打开已登录的电脑版微信主窗口，并保持窗口打开。'
        exit 2
    }
    $handle = [IntPtr]$windows[0].MainWindowHandle
    if ($request.background -and [WeChatScreen]::IsIconic($handle)) {
        if ($request.mode -eq 'probe') {
            '检测到最小化的微信，执行时将在其他窗口后方核对登录状态。'
            exit 0
        }
        $minimizeAfter = [WeChatScreen]::ShowWindowAsync($handle,4)
        Start-Sleep -Milliseconds 100
        if (-not $minimizeAfter -or -not [WeChatScreen]::Background($handle,$windows[0].Id) -or
            -not [WeChatScreen]::SetWindowPos($handle,[IntPtr]1,0,0,0,0,0x613)) {
            '暂时无法在后台读取最小化的微信，请还原微信窗口后切回其他应用。'
            exit 2
        }
        Start-Sleep -Milliseconds 400
    }
    if (-not $request.background -and $request.mode -in @('send', 'check')) {
        $minimumIdle = if ($request.immediate) { 1200 } else { 3500 }
        for ($wait = 0; $wait -lt 40 -and [WeChatScreen]::IdleMilliseconds() -lt $minimumIdle; $wait++) {
            Start-Sleep -Milliseconds 250
        }
        if ([WeChatScreen]::IdleMilliseconds() -lt $minimumIdle) {
            if ($request.mode -eq 'check') { '键鼠正在使用。请再次点击核对会话，再暂停操作几秒。' }
            elseif ($request.immediate) { '键鼠仍在使用，本次未发送。请在任务记录中重试，并暂停操作几秒。' }
            else { '等待键鼠空闲。请保持微信打开并暂停操作约 1 分钟，定时任务会再次检查。' }
            exit 2
        }
    }
    if (-not $request.background -and [WeChatScreen]::IsIconic($handle)) {
        $null = [WeChatScreen]::ShowWindowAsync($handle, 9)
        Start-Sleep -Milliseconds 250
    }
    if (-not $request.background -and $request.mode -notin @('probe','verify') -and [WeChatScreen]::GetForegroundWindow() -ne $handle) {
        $null = [WeChatScreen]::SetForegroundWindow($handle)
        Start-Sleep -Milliseconds 150
        if ([WeChatScreen]::GetForegroundWindow() -ne $handle) {
            'Windows 没有把已打开的微信切换到前台。'
            exit 2
        }
    }
    $rect = [WeChatScreen+RECT]::new()
    if (-not [WeChatScreen]::GetWindowRect($handle, [ref]$rect)) { throw '无法取得微信窗口尺寸。' }
    $scale = [WeChatScreen]::GetDpiForWindow($handle) / 96.0
    $width = [int](($rect.Right - $rect.Left) / $scale)
    $height = [int](($rect.Bottom - $rect.Top) / $scale)
    if ($width -lt 540 -and $height -lt 680) {
        '请在电脑版微信扫码或用手机确认登录，完成后保持聊天主窗口打开。'
        exit 2
    }
    if ($width -lt 680 -or $height -lt 600) { throw '微信窗口偏小，请扩大到至少 680×600。' }
    $search = @(Read-Zone 67 37 136 38 | Where-Object { $_.Text -cmatch '^(?:Q\s*)?(?:搜索|搜尋|Search)$' })
    if ($search.Count -ne 1) {
        '无法在微信窗口核对搜索框，请先回到微信聊天页并关闭搜索。'
        exit 2
    }
    if ($request.mode -eq 'probe') { '微信聊天窗口已就绪。'; exit 0 }
    if ($request.mode -eq 'verify') {
        Confirm-Chat $request.target
        if ((Get-OutgoingBubble) -ceq ($request.message -replace '\s', '')) {
            '已复核当前会话，底部的发送气泡与测试正文一致。'
            exit 5
        }
        '未识别到匹配的末条发送气泡。'
        exit 4
    }

    if ($request.background) {
        . (Join-Path $PSScriptRoot 'wechat_background.ps1')
        Invoke-Background
        throw '后台操作未完成。'
    }
    $selfMatches = @()
    if ($request.target -cin @('文件传输助手', '檔案傳輸助手', 'File Transfer')) {
        $selfMatches = @(Read-Zone 250 33 340 45 | Where-Object { $_.Text -ceq $request.target })
    }
    if ($selfMatches.Count -ne 1) {
        Select-ChatResult $request.target -GroupOnly:([bool]$request.mention)
        Start-Sleep -Milliseconds 550
    }
    Confirm-Chat $request.target
    if ($request.mode -eq 'check') { '已通过屏幕文字核对微信聊天标题。'; exit 0 }
    if ($request.mode -ne 'send' -or $request.message -match '[\x00-\x1f]' -or
        [string]::IsNullOrWhiteSpace($request.message)) {
        throw '屏幕识别模式仅发送非空的单行纯文本。'
    }

    $composeY = $height - 163
    $composeWidth = [Math]::Min(650, $width - 275)
    $prefix = ''
    $draft = Read-Composer $request.target $composeY
    if ([string]::IsNullOrEmpty($draft)) {
        if (@(Read-Zone 259 $composeY $composeWidth 92).Count -gt 0) { throw '输入区已有内容，保留现有草稿。' }
        Confirm-Chat $request.target
        Assert-Foreground
        if ($request.mention) {
            $prefix = Select-GroupMember $request.mention
            Assert-Foreground
        }
        if (-not [WeChatScreen]::TypeText($request.message)) { throw '无法填写微信消息正文。' }
        Start-Sleep -Milliseconds 300
    } elseif ($selfMatches.Count -ne 1 -or $draft -cne $request.message) {
        throw '输入区已有文字，保留现有草稿。'
    }
    if ((Read-Composer $request.target $composeY) -cne ($prefix + $request.message)) {
        throw '输入区文字与待发正文无法精确匹配，请在微信里核对。'
    }
    Confirm-Chat $request.target
    $previousBubble = Get-OutgoingBubble
    Assert-Foreground
    $sendAttempted = $true
    [System.Windows.Forms.SendKeys]::SendWait('%s')
    Start-Sleep -Milliseconds 1500
    Confirm-Chat $request.target
    if ((Read-Composer $request.target $composeY).Length -gt 0 -or
        @(Read-Zone 259 $composeY $composeWidth 92).Count -gt 0) { throw '已触发发送，但输入区仍有文字。' }
    $latest = Get-OutgoingBubble
    $expected = ($prefix + $request.message) -replace '\s', ''
    if ($latest -and $latest -ceq $expected -and $latest -cne $previousBubble) {
        '已发送，已核对微信会话中的新消息气泡。'
        exit 5
    }
    '已提交给微信，未能独立确认新消息气泡，请查看会话。'
    exit 0
} catch {
    $_.Exception.Message
    if ($sendAttempted) { exit 4 }
    exit 3
} finally {
    if ($minimizeAfter -and [WeChatScreen]::Background($handle,$windows[0].Id)) {
        $null=[WeChatScreen]::ShowWindowAsync($handle,7)
    }
}
