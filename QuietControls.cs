// Windows PowerShell's managed UIAutomationClient does not expose
// IUIAutomation2.AutoSetFocus. Use the system type library in memory so
// the two mutating calls can explicitly opt out of automatic focus.
using System;
using System.Reflection;
using System.Runtime.InteropServices;

public sealed class QuietControls : ITypeLibImporterNotifySink {
    [DllImport("oleaut32.dll", CharSet=CharSet.Unicode, PreserveSig=false)]
    static extern void LoadTypeLibEx(string path, int kind, out System.Runtime.InteropServices.ComTypes.ITypeLib library);
    public void ReportEvent(ImporterEventKind kind, int code, string message) {}
    public Assembly ResolveRef(object library) { throw new NotSupportedException(); }

    readonly Assembly interop;
    readonly object client;
    readonly object root;
    readonly int pid;
    object value, button, submit;
    public string Name { get; private set; }
    public string Identity { get; private set; }
    public string Draft { get; private set; }
    public bool Enabled { get; private set; }
    object choice, sessionItem;
    public string SessionName { get; private set; }
    public string SessionIdentity { get; private set; }

    // Import the installed Windows definitions instead of hard-coding COM
    // vtable offsets. REGKIND_NONE (2) leaves registration unchanged.
    public QuietControls(IntPtr handle, int pid) : this(handle,pid,false) {}
    public QuietControls(IntPtr handle, int pid, bool independent) {
        this.pid=pid;
        System.Runtime.InteropServices.ComTypes.ITypeLib library;
        LoadTypeLibEx(System.IO.Path.Combine(Environment.SystemDirectory,"UIAutomationCore.dll"),2,out library);
        interop = new TypeLibConverter().ConvertTypeLibToAssembly(library, "UiaInterop.dll",
            TypeLibImporterFlags.None, this, null, null, "UIA", null);
        client = Activator.CreateInstance(interop.GetType("UIA.CUIAutomation8Class",true));
        Call(client,"IUIAutomation2","set_AutoSetFocus",0);
        RequirePassive();
        root = Call(client,"IUIAutomation2","ElementFromHandle",handle);
        if ((IntPtr)Element(root,"get_CurrentNativeWindowHandle")!=handle ||
            (int)Element(root,"get_CurrentProcessId")!=pid || (int)Element(root,"get_CurrentIsEnabled")==0)
            throw new InvalidOperationException();
        string kind=(string)Element(root,"get_CurrentClassName");
        string expected=independent ? "mmui::ChatSingleWindow" : "mmui::MainWindow";
        if (kind!=expected && !System.Text.RegularExpressions.Regex.IsMatch(kind,@"^Qt[0-9A-Za-z_]*QWindowIcon$"))
            throw new InvalidOperationException();
    }

    object Call(object obj, string name, string method, params object[] args) {
        return interop.GetType("UIA."+name,true).GetMethod(method).Invoke(obj,args);
    }

    object Element(object obj, string method, params object[] args) {
        return Call(obj,"IUIAutomationElement",method,args);
    }

    string Id(object item) {
        int[] id=(int[])Element(item,"GetRuntimeId");
        if (id==null || id.Length==0) throw new InvalidOperationException();
        return String.Join(".",id);
    }

    static bool Matches(string id, string suffix) {
        return id==suffix || id.EndsWith("."+suffix,StringComparison.Ordinal);
    }

    object Nodes() {
        RequirePassive();
        if ((int)Element(root,"get_CurrentIsEnabled")==0) throw new InvalidOperationException();
        object cache=Call(client,"IUIAutomation2","CreateCacheRequest");
        // ProcessId, ControlType, AutomationId, ClassName. Do not cache message text.
        foreach (int property in new int[]{30002,30003,30011,30012})
            Call(cache,"IUIAutomationCacheRequest","AddProperty",property);
        object condition=Call(client,"IUIAutomation2","CreateTrueCondition");
        object scope=Enum.ToObject(interop.GetType("UIA.TreeScope",true),4);
        return Element(root,"FindAllBuildCache",scope,condition,cache);
    }

    // Only a named session-list item with SelectionItem is eligible. No
    // double-click, keyboard focus, search edit or Invoke on a conversation.
    public int FindSession(string query, bool exactOnly) {
        choice=sessionItem=null;
        SessionName=SessionIdentity=null;
        if (String.IsNullOrWhiteSpace(query)) return 0;
        object items=Nodes();
        int count=(int)Call(items,"IUIAutomationElementArray","get_Length");
        int matches=0;
        for (int i=0;i<count;i++) {
            object item=Call(items,"IUIAutomationElementArray","GetElement",i);
            int type=(int)Element(item,"get_CachedControlType");
            if ((type!=50007 && type!=50029) || (int)Element(item,"get_CachedProcessId")!=pid) continue;
            object select=Element(item,"GetCurrentPattern",10010);
            if (select==null) continue;
            object list=Call(select,"IUIAutomationSelectionItemPattern","get_CurrentSelectionContainer");
            if (list==null || (int)Element(list,"get_CurrentProcessId")!=pid) continue;
            string id=(string)Element(list,"get_CurrentAutomationId") ?? "";
            string cls=(string)Element(list,"get_CurrentClassName") ?? "";
            if (!Matches(id,"session_list") && !Matches(id,"session_list_view") &&
                !Matches(id,"chat_session_list") && cls!="mmui::SessionListView") continue;
            string name=((string)Element(item,"get_CurrentName") ?? "").Split('\n','\r')[0].Trim().TrimStart('\x7f',' ');
            if (name.Length>120 || name.Contains("…") || name.Contains("...") ||
                (name!=query && (exactOnly || query.Length<2 || !name.Contains(query)))) continue;
            if (++matches>1) { choice=sessionItem=null; return matches; }
            if ((int)Element(item,"get_CurrentIsEnabled")==0) throw new InvalidOperationException();
            SessionName=name;
            SessionIdentity=Id(list)+"/"+Id(item);
            sessionItem=item;
            choice=select;
        }
        return matches;
    }

    public void SelectSession() {
        RequirePassive();
        if (choice==null || sessionItem==null ||
            (int)Element(sessionItem,"get_CurrentIsEnabled")==0 ||
            ((string)Element(sessionItem,"get_CurrentName") ?? "").Split('\n','\r')[0].Trim().TrimStart('\x7f',' ')!=SessionName)
            throw new InvalidOperationException();
        Call(choice,"IUIAutomationSelectionItemPattern","Select");
        choice=sessionItem=null;
    }

    public void Read() {
        object items=Nodes();
        int count=(int)Call(items,"IUIAutomationElementArray","get_Length");
        object title=null,field=null;
        submit=null;
        for(int i=0;i<count;i++) {
            object item=Call(items,"IUIAutomationElementArray","GetElement",i);
            if ((int)Element(item,"get_CachedProcessId")!=pid) continue;
            string id=(string)Element(item,"get_CachedAutomationId") ?? "";
            if (Matches(id,"current_chat_name_label")) {
                if (title!=null) throw new InvalidOperationException();
                title=item;
            } else if (Matches(id,"chat_input_field") ||
                       ((int)Element(item,"get_CachedControlType")==50004 &&
                        (string)Element(item,"get_CachedClassName")=="mmui::ChatInputField")) {
                if (field!=null) throw new InvalidOperationException();
                field=item;
            } else if ((int)Element(item,"get_CachedControlType")==50000) {
                string label=(string)Element(item,"get_CurrentName");
                if (label=="发送" || label=="发送(S)" || label=="傳送" || label=="Send" || label=="Send(S)") {
                    if (submit!=null) throw new InvalidOperationException();
                    submit=item;
                }
            }
        }
        if (title==null || field==null || submit==null || (int)Element(field,"get_CurrentIsEnabled")==0)
            throw new InvalidOperationException();
        Name=((string)Element(title,"get_CurrentName")??"").TrimStart('\x7f',' ');
        Identity=Id(title)+"/"+Id(field)+"/"+Id(submit);
        value=Element(field,"GetCurrentPattern",10002);
        button=Element(submit,"GetCurrentPattern",10000);
        if (value==null || button==null || (int)Call(value,"IUIAutomationValuePattern","get_CurrentIsReadOnly")!=0)
            throw new InvalidOperationException();
        Draft=(string)Call(value,"IUIAutomationValuePattern","get_CurrentValue");
        Enabled=(int)Element(submit,"get_CurrentIsEnabled")!=0;
        if (Name!=((string)Element(title,"get_CurrentName")??"").TrimStart('\x7f',' ')) throw new InvalidOperationException();
    }

    void RequirePassive() {
        if ((int)Call(client,"IUIAutomation2","get_AutoSetFocus")!=0) throw new InvalidOperationException();
    }

    public void SetValue(string text) {
        RequirePassive();
        if ((int)Call(value,"IUIAutomationValuePattern","get_CurrentIsReadOnly")!=0 ||
            (string)Call(value,"IUIAutomationValuePattern","get_CurrentValue")!=String.Empty)
            throw new InvalidOperationException();
        Call(value,"IUIAutomationValuePattern","SetValue",text);
    }

    public void Invoke() {
        RequirePassive();
        Call(button,"IUIAutomationInvokePattern","Invoke");
    }
}
