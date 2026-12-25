// Read the native MSAA client tree without activating the window. This is
// separate from UI Automation: a Qt client can publish only IAccessible.
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using Accessibility;
using Role = System.Windows.Forms.AccessibleRole;
using State = System.Windows.Forms.AccessibleStates;

public sealed class LegacyChat {
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left,Top,Right,Bottom; }
    [DllImport("oleacc.dll")] static extern int AccessibleObjectFromWindow(
        IntPtr h,uint id,ref Guid iid,[MarshalAs(UnmanagedType.Interface)] out IAccessible obj);
    [DllImport("oleacc.dll")] static extern int AccessibleChildren(
        IAccessible obj,int start,int count,
        [Out,MarshalAs(UnmanagedType.LPArray,ArraySubType=UnmanagedType.Struct,SizeParamIndex=2)] object[] children,
        out int actual);
    [DllImport("oleacc.dll")] static extern int WindowFromAccessibleObject(IAccessible obj,out IntPtr window);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h,uint flag);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Rect rect);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);

    readonly IntPtr hwnd;
    readonly uint pid;
    readonly bool independent,visible,iconic;
    readonly double dpi;
    Rect frame;
    const int MaxNodes=1800;
    readonly List<Node> rows=new List<Node>();
    Node title,edit,button,choice;
    bool complete;
    // Structural counts are independent of matching. Panels, scroll bars and
    // window frames may all be present even if the chat itself is absent.
    public int Nodes {get;private set;}
    public int TextRoles {get;private set;}
    public int LabelRoles {get;private set;}
    public int ButtonRoles {get;private set;}
    public int ListRoles {get;private set;}
    public int UnknownRoles {get;private set;}
    public int Titles {get;private set;}
    public int Editors {get;private set;}
    public int Buttons {get;private set;}
    public int Sessions {get{return rows.Count;}}
    public string Name {get;private set;}
    public string Identity {get;private set;}
    public string Draft {get;private set;}
    public bool Enabled {get;private set;}
    public string SessionName {get;private set;}
    public string SessionIdentity {get;private set;}
    public bool Complete {get{return complete;}}

    sealed class Node {
        public IAccessible Acc;
        public int Key;
        public string Path;
        public Role Role;
        public Node SessionList;
        public string Label {get{return (Acc.get_accName(Key)??"").Trim().TrimStart('\x7f',' ');}}
        public State Flags {
            get {
                object value=Acc.get_accState(Key);
                if (!(value is int)) throw new InvalidOperationException();
                return (State)(int)value;
            }
        }
        public string RowName {
            get {return Label.Split('\r','\n')[0].Trim();}
        }
    }

    public LegacyChat(IntPtr handle,uint owner,bool single,double scale) {
        hwnd=handle; pid=owner; independent=single; dpi=scale;
        visible=IsWindowVisible(hwnd); iconic=IsIconic(hwnd);
        if (!GetWindowRect(hwnd,out frame) || dpi<=0 || (!single && visible && !iconic)) throw new InvalidOperationException();
        Guard(null);
    }
    void Guard(Node n) {
        uint owner,front;
        Rect r;
        GetWindowThreadProcessId(hwnd,out owner);
        GetWindowThreadProcessId(GetForegroundWindow(),out front);
        if (owner!=pid || pid==0 || front==0 || front==pid || !IsWindowEnabled(hwnd) ||
            IsWindowVisible(hwnd)!=visible || IsIconic(hwnd)!=iconic || !GetWindowRect(hwnd,out r) || !r.Equals(frame))
            throw new InvalidOperationException();
        if (n==null) return;
        IntPtr h;
        if (WindowFromAccessibleObject(n.Acc,out h)!=0 || h==IntPtr.Zero ||
            (h!=hwnd && GetAncestor(h,2)!=hwnd)) throw new InvalidOperationException();
        GetWindowThreadProcessId(h,out owner);
        if (owner!=pid) throw new InvalidOperationException();
    }

    static bool IsLabel(string text,params string[] names) {
        foreach(string s in names) if(String.Equals(s,text,StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }
    static bool Valid(string text) {
        return !String.IsNullOrWhiteSpace(text) && text.Length<=120 && !text.Contains("…") &&
            !text.Contains("...") && !System.Text.RegularExpressions.Regex.IsMatch(text,@"[\x00-\x1f]");
    }
    static bool SendLabel(string label) {
        return IsLabel(label,"发送","发送(S)","傳送","傳送(S)","Send","Send(S)");
    }
    // Geometry only identifies candidates. All writes use IAccessible methods
    // on the verified objects; there are no screen-coordinate clicks.
    bool InRegion(Node n) {
        int x,y,w,h;
        try { n.Acc.accLocation(out x,out y,out w,out h,n.Key); }
        catch (COMException) {return false;}
        int width=frame.Right-frame.Left, height=frame.Bottom-frame.Top;
        x-=frame.Left; y-=frame.Top;
        if(w<=0 || h<=0 || x<0 || y<0 || x+w>width+2 || y+h>height+2) return false;
        if(n.Role==Role.StaticText) return y<85*dpi && y+h<=110*dpi && x>=(independent?4:166)*dpi;
        if(n.Role==Role.Text) return y>=height*.48 && x>=(independent?0:135)*dpi && w>=135*dpi;
        return false;
    }
    void Walk(IAccessible obj,string path,int level,bool heading,Node session) {
        if(level>24) throw new InvalidOperationException();
        int count=obj.accChildCount,actual;
        if(count==0) return;
        if(count<0 || Nodes+count>MaxNodes) throw new InvalidOperationException();
        object[] children=new object[count];
        if(AccessibleChildren(obj,0,count,children,out actual)<0 || actual!=count) throw new InvalidOperationException();
        for(int i=0;i<actual;i++) {
            IAccessible next=children[i] as IAccessible;
            int child=0;
            if (next==null) {
                if(!(children[i] is int) || (int)children[i]<=0) throw new InvalidOperationException();
                child=(int)children[i];
                // Some providers return a child ID for an object that also
                // has its own descendants. Resolve both forms of MSAA nodes.
                try { next=obj.get_accChild(child) as IAccessible; } catch (COMException) {}
                if(next!=null) child=0;
            }
            Node n=new Node{Acc=next??obj,Key=child,Path=path+"/"+i+"."+child};
            object role=n.Acc.get_accRole(n.Key);
            if(++Nodes>MaxNodes) throw new InvalidOperationException();
            if(!(role is int)) { UnknownRoles++; continue; }
            n.Role=(Role)(int)role;
            if(!Enum.IsDefined(typeof(Role),n.Role)) { UnknownRoles++; continue; }
            if(n.Role==Role.ListItem) {
                if(session!=null) {n.SessionList=session;rows.Add(n);}
                continue;
            }
            if(n.Role==Role.List) {
                ListRoles++;
                // Never enumerate chat history, notifications or search hits.
                if(next!=null && IsLabel(n.Label,"会话","會話","对话","對話","最近会话","聊天","Chats","session_list"))
                    Walk(next,n.Path,level+1,false,n);
                continue;
            }
            // Read page and toolbar containers, but never interpret a tab's
            // own caption as the chat title. No tab is selected or invoked.
            if(n.Role==Role.PageTabList || n.Role==Role.PageTab || n.Role==Role.ToolBar) {
                if(next==null) continue;
                State flags=n.Flags;
                if((flags & State.Unavailable)!=0) continue;
                if(n.Role==Role.PageTab && (flags & (State.Selectable|State.Selected))==State.Selectable) continue;
                Walk(next,n.Path,level+1,heading,session);
                continue;
            }
            if(n.Role==Role.Application || n.Role==Role.Window || n.Role==Role.Client || n.Role==Role.Pane || n.Role==Role.Grouping ||
                n.Role==Role.PropertyPage || n.Role==Role.None) {
                if(next==null) continue;
                bool header=heading || (n.Role==Role.Grouping &&
                    IsLabel(n.Label,"聊天标题","会话标题","聊天標題","Chat header","Chat title"));
                Walk(next,n.Path,level+1,header,session);
                continue;
            }
            if(session!=null) continue;
            if(n.Role==Role.StaticText) LabelRoles++;
            if(n.Role==Role.Text) TextRoles++;
            if(n.Role==Role.PushButton) ButtonRoles++;
            if(n.Role==Role.StaticText && (heading || InRegion(n))) {
                string label=n.Label;
                if(Valid(label) && !IsLabel(label,"微信","Weixin","WeChat","搜索","搜尋","Search")) {
                    Titles++; title=n;
                }
            } else if(n.Role==Role.Text && (n.Flags & (State.ReadOnly|State.Protected|State.Unavailable))==0) {
                string label=n.Label;
                if(!IsLabel(label,"搜索","搜尋","Search") && (InRegion(n) ||
                    IsLabel(label,"消息输入框","聊天输入框","输入消息","输入文字","訊息輸入框","Message input","Type a message","chat_input_field"))) {
                    Editors++; edit=n;
                }
            } else if(n.Role==Role.PushButton && SendLabel(n.Label)) {
                Buttons++; button=n;
            }
        }
    }
    public void Read() {
        Guard(null);
        rows.Clear(); choice=title=edit=button=null; complete=false;
        Name=Draft=Identity=SessionName=SessionIdentity=null;
        Enabled=false; Nodes=Titles=Editors=Buttons=0;
        LabelRoles=TextRoles=ButtonRoles=ListRoles=UnknownRoles=0;
        IAccessible root;
        Guid id=typeof(IAccessible).GUID;
        if(AccessibleObjectFromWindow(hwnd,0xFFFFFFFC,ref id,out root)!=0 || root==null)
            throw new InvalidOperationException();
        Walk(root,"msaa",0,false,null);
        Guard(null); complete=true;
        if(Titles!=1 || Editors!=1 || Buttons!=1) throw new InvalidOperationException();
        Guard(title); Guard(edit); Guard(button);
        Name=title.Label;
        Draft=edit.Acc.get_accValue(edit.Key);
        Enabled=(button.Flags & State.Unavailable)==0;
        if(!Valid(Name) || Draft==null || title.Label!=Name) throw new InvalidOperationException();
        Identity=title.Path+"|"+edit.Path+"|"+button.Path;
    }
    public int FindSession(string query,bool exactOnly) {
        Guard(null);
        if(!complete || independent) return 0;
        int count=0;
        choice=null;
        foreach(Node row in rows) {
            string name=row.RowName;
            if(!Valid(name) || (name!=query && (exactOnly || query.Length<2 || !name.Contains(query)))) continue;
            if(++count>1) {choice=null;return count;}
            SessionName=name;
            SessionIdentity=row.Path;
            choice=row;
        }
        return count;
    }
    public bool CanSelectSession() {
        if(choice==null || choice.SessionList==null || independent || (visible && !iconic)) return false;
        Guard(choice.SessionList); Guard(choice);
        // Some providers still mark rows as selectable in a disabled list.
        return (choice.SessionList.Flags & State.Unavailable)==0 &&
            (choice.Flags & (State.Selectable|State.Unavailable))==State.Selectable && choice.RowName==SessionName;
    }
    public void SelectSession() {
        if(!CanSelectSession()) throw new InvalidOperationException();
        if(Identity!=null) Check("",false);
        // SELFLAG_TAKESELECTION only. No TAKEFOCUS or default row action.
        choice.Acc.accSelect(2,choice.Key);
        choice=null;
    }
    void Check(string draft,bool active) {
        if(!complete || Identity==null || Titles!=1 || Editors!=1 || Buttons!=1) throw new InvalidOperationException();
        Guard(title); Guard(edit); Guard(button);
        if(!SendLabel(button.Label) || (edit.Flags & (State.Unavailable|State.Protected|State.ReadOnly))!=0 ||
            ((button.Flags & State.Unavailable)==0)!=active ||
            edit.Acc.get_accValue(edit.Key)!=draft || title.Label!=Name) throw new InvalidOperationException();
        Guard(null);
    }
    public void SetValue(string text) {
        Check("",false);
        edit.Acc.set_accValue(edit.Key,text);
    }
    public void Invoke() {
        if(String.IsNullOrWhiteSpace(Draft)) throw new InvalidOperationException();
        Check(Draft,true);
        button.Acc.accDoDefaultAction(button.Key);
    }
}
