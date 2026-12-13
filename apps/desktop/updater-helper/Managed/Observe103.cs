#if CHIEF_PAIR_ONLY
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace ChiefUpdater;

// For authenticated in-process callers holding an independent transaction
// lease. Capture is a measurement for the issuer. It grants no authority.
internal sealed class Observe103 : IDisposable
{
    const string Lock = ".observe103.lock", Owner = ".observe103.owner";
    const string Domain = "chief.observe103.v1";
    const uint Read = 0x80000000, Write = 0x40000000;
    const uint DirectoryFlag = 0x02000000, NoFollow = 0x00200000;
    const uint Reject = 0x400 | 0x40 | 0x1000 | 0x40000 | 0x400000; // reparse/device/offline/recall
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false,true);

    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    static extern SafeFileHandle CreateFileW(string name,uint access,uint share,IntPtr security,uint creation,uint flags,IntPtr template);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    static extern uint GetFinalPathNameByHandleW(SafeFileHandle file,StringBuilder text,uint length,uint flags);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandleEx(SafeFileHandle file,int kind,[Out] byte[] data,uint size);
    [DllImport("advapi32.dll",ExactSpelling=true)]
    static extern uint GetSecurityInfo(SafeFileHandle h,int type,uint mask,out IntPtr user,out IntPtr group,
                                        out IntPtr dacl,IntPtr sacl,out IntPtr descriptor);
    [DllImport("advapi32.dll",ExactSpelling=true)]
    static extern uint GetSecurityDescriptorLength(IntPtr descriptor);
    [DllImport("kernel32.dll",ExactSpelling=true)]
    static extern IntPtr LocalFree(IntPtr h);

    static void Require(bool ok) { if (!ok) throw Denied(); }
    static InvalidOperationException Denied() => new InvalidOperationException("Transaction observation held.");
    static bool Hex(string text,int size=64) => text!=null && text.Length==size &&
        Regex.IsMatch(text,@"\A[0-9a-f]+\z") && text.Trim('0').Length!=0;
    static string Print(byte[] bytes) => BitConverter.ToString(bytes).Replace("-","").ToLowerInvariant();
    static string Hash(byte[] bytes) {
        using var h=SHA256.Create();
        return Print(h.ComputeHash(bytes));
    }
    static string Hash(params string[] items) {
        using var buffer=new MemoryStream();
        using(var w=new BinaryWriter(buffer,Utf8,true)) foreach(string field in items) w.Write(field);
        return Hash(buffer.ToArray());
    }
    static string Actor() {
        using var id=WindowsIdentity.GetCurrent();
        return Hash("actor",id.User!.Value);
    }
    static void Part(string name) {
        Require(name.Length>0 && name.Length<=180 && !name.EndsWith(" ",StringComparison.Ordinal) &&
            !name.EndsWith(".",StringComparison.Ordinal) && name.IndexOfAny(Path.GetInvalidFileNameChars())<0 &&
            !Regex.IsMatch(name,@"\A(?:CON|AUX|PRN|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³]) *(?:\.|\z)",
                RegexOptions.IgnoreCase|RegexOptions.CultureInvariant));
    }
    static string PathCheck(string root) {
        Require(Regex.IsMatch(root,@"\A[A-Za-z]:\\[^\\]") && root.Length<=223 && Path.GetFullPath(root)==root);
        foreach(var part in root.Substring(3).Split('\\')) Part(part);
        return root;
    }
    static bool Below(string candidate,string root) => candidate.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase);
    static byte[] Info(SafeFileHandle h,int kind,int length) {
        var data=new byte[length];
        Require(GetFileInformationByHandleEx(h,kind,data,(uint)length));
        return data;
    }
    static string Identity(SafeFileHandle h) {
        var id=Info(h,18,24); // volume serial and FILE_ID_128
        Require(id.Skip(8).Any(b=>b!=0));
        return Hash(id);
    }
    static string Security(SafeFileHandle h) {
        Require(GetSecurityInfo(h,1,7,out var owner,out var group,out var dacl,IntPtr.Zero,out var sd)==0);
        try {
            Require(owner!=IntPtr.Zero && group!=IntPtr.Zero && dacl!=IntPtr.Zero && sd!=IntPtr.Zero);
            var length=GetSecurityDescriptorLength(sd);
            Require(length>0 && length<=1024*1024);
            var data=new byte[length];
            Marshal.Copy(sd,data,0,data.Length);
            var security=new RawSecurityDescriptor(data,0);
            Require((security.ControlFlags & ControlFlags.DiscretionaryAclPresent)!=0 && security.DiscretionaryAcl!=null);
            return Hash(data);
        } finally { LocalFree(sd); }
    }
    static void Streams(SafeFileHandle h,bool dir,long size) {
        // FILE_STREAM_INFO. A directory has no unnamed stream. For ordinary
        // files even one additional empty stream is a stop.
        var stream=new byte[4096];
        if(!GetFileInformationByHandleEx(h,7,stream,(uint)stream.Length)) {
            Require(dir && Marshal.GetLastWin32Error()==38); // ERROR_HANDLE_EOF on a directory without streams
            return;
        }
        int length=BitConverter.ToInt32(stream,4);
        Require(BitConverter.ToInt32(stream,0)==0 && (dir ? length==0 :
            length==14 && Encoding.Unicode.GetString(stream,24,length)=="::$DATA" &&
            BitConverter.ToInt64(stream,8)==size));
    }
    static string Stamp(SafeFileHandle h,bool dir,bool content) {
        var basic=Info(h,0,40);
        uint attrs=BitConverter.ToUInt32(basic,32);
        Require((attrs & Reject)==0 && ((attrs & 0x10)!=0)==dir);
        var info=Info(h,1,24);
        Require(info[20]==0 && (info[21]!=0)==dir && (dir || BitConverter.ToUInt32(info,16)==1));
        Streams(h,dir,BitConverter.ToInt64(info,8));
        // File access time is volatile. Data member modification and change
        // times, allocation and length are stable. Control writes intentionally
        // change these fields, so verify the exact control bytes separately.
        Array.Clear(basic,8,8);
        if(!content) Array.Clear(basic,16,16);
        return Hash(Identity(h),Security(h),Hash(basic),content?Hash(info):"");
    }
    static void VerifyName(SafeFileHandle h,string name) {
        var path=new StringBuilder(1024);
        var n=GetFinalPathNameByHandleW(h,path,(uint)path.Capacity,0);
        Require(n>0 && n<path.Capacity && string.Equals(path.ToString(),@"\\?\"+name,StringComparison.OrdinalIgnoreCase));
    }
    readonly Stack<IDisposable> held=new Stack<IDisposable>();
    readonly TaskCompletionSource<bool> lost=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly object gate=new object();
    readonly string root, location, request, layout, transaction;
    readonly string[] names;
    readonly Dictionary<string,SafeFileHandle> folders=new Dictionary<string,SafeFileHandle>(StringComparer.Ordinal);
    readonly Dictionary<string,FileStream> data=new Dictionary<string,FileStream>(StringComparer.Ordinal);
    SafeFileHandle controls=null!;
    FileStream locked=null!;
    FileStream? owner;
    string expected="", dataId="", lockId="", receiptId="", proof="";
    bool disposed;
    internal Task Lost => lost.Task;
    internal string Receipt { get; private set; } = "";
    T Hold<T>(T obj) where T:IDisposable { held.Push(obj); return obj; }

    Observe103(string root,string layout,string tx,string[] members,string? receiptRoot) {
        this.root=PathCheck(root);
        this.layout=layout;
        this.transaction=tx;
        location=receiptRoot==null ? root : PathCheck(receiptRoot);
        Require(location==root || (!Below(location,root) && !Below(root,location) &&
            !location.Equals(root,StringComparison.OrdinalIgnoreCase)));
        Require((layout=="standard" || layout=="adopted") && Hex(tx,32) && members.Length>0 && members.Length<=10000);
        names=(string[])members.Clone();
        Array.Sort(names,StringComparer.Ordinal);
        var all=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(string name in names) {
            Require(all.Add(name) && !Path.IsPathRooted(name) && name.Length+root.Length<247 &&
                !name.StartsWith(".observe103",StringComparison.OrdinalIgnoreCase));
            foreach(var piece in name.Split('\\')) Part(piece);
        }
        request=Hash(Domain,Actor(),root,layout,tx,Hash(names));
    }

    SafeFileHandle Open(string name,bool dir,uint access,uint share,uint creation) {
        var h=Hold(CreateFileW(name,access,share,IntPtr.Zero,creation,
            NoFollow | (dir ? DirectoryFlag : 0u),IntPtr.Zero));
        Require(!h.IsInvalid);
        VerifyName(h,name);
        uint attrs=BitConverter.ToUInt32(Info(h,0,40),32);
        Require((attrs&Reject)==0 && ((attrs&16)!=0)==dir);
        return h;
    }
    SafeFileHandle Chain(string dir) {
        var drive=new DriveInfo(dir.Substring(0,3));
        Require(drive.DriveType==DriveType.Fixed && drive.DriveFormat=="NTFS");
        string path=dir.Substring(0,3);
        SafeFileHandle h=Open(path,true,128,3,3);
        var volume=BitConverter.ToUInt64(Info(h,18,24),0);
        foreach(string part in dir.Substring(3).Split('\\')) {
            path=Path.Combine(path,part);
            h=Open(path,true,path==dir ? 0x20081u:128u,3,3);
            Require(BitConverter.ToUInt64(Info(h,18,24),0)==volume);
        }
        return h;
    }
    FileStream FileHandle(string name,bool control=false,bool writer=false,uint create=3) {
        var h=Open(name,false,writer?Read|Write:Read,control?0u:1u,create);
        return Hold(new FileStream(h,writer?FileAccess.ReadWrite:FileAccess.Read,65536,false));
    }
    void Exclude(string id) {
        // A non-inheritable system object keyed by the opened directory ID.
        // Unlike a mutex, disposal from a continuation has no thread affinity.
        Hold(new Semaphore(0,1,@"Global\ChiefObserve103-"+id,out bool fresh));
        Require(fresh);
    }
    void Pin() {
        var top=Chain(root);
        dataId=Identity(top);
        Exclude(dataId);
        folders.Add("",top);
        foreach(string name in names) {
            string parent="";
            foreach(var part in name.Split('\\').Reverse().Skip(1).Reverse()) {
                parent=parent=="" ? part : parent+"\\"+part;
                if(!folders.ContainsKey(parent)) folders.Add(parent,Open(Path.Combine(root,parent),true,0x20081,3,3));
            }
            data.Add(name,FileHandle(Path.Combine(root,name)));
        }
    }
    void Inventory() {
        var children=folders.Keys.Where(n=>n!="").Concat(names).ToLookup(p=>Path.GetDirectoryName(p)??"",
            p=>Path.GetFileName(p),StringComparer.Ordinal);
        foreach(var dir in folders.Keys) {
            var actual=Directory.GetFileSystemEntries(Path.Combine(root,dir)).Select(Path.GetFileName)
                .Where(n=>!(dir=="" && location==root && (n==Lock || n==Owner))).OrderBy(n=>n,StringComparer.Ordinal);
            Require(actual.SequenceEqual(children[dir].OrderBy(n=>n,StringComparer.Ordinal)));
        }
    }
    string Measure() {
        Inventory();
        var items=new List<string>{request,Actor()};
        foreach(var row in folders.OrderBy(p=>p.Key,StringComparer.Ordinal)) {
            items.Add(row.Key);
            items.Add(Stamp(row.Value,true,false));
        }
        foreach(string name in names) {
            var file=data[name];
            var initial=Stamp(file.SafeFileHandle,false,true);
            file.Position=0;
            using var hash=SHA256.Create();
            items.Add(name); items.Add(initial); items.Add(Print(hash.ComputeHash(file)));
            Require(Stamp(file.SafeFileHandle,false,true)==initial);
        }
        Inventory();
        return Hash(items.ToArray());
    }
    string[] ControlList() => Directory.GetFileSystemEntries(location).Select(Path.GetFileName)
            .Where(n=>location!=root || n.StartsWith(".observe103",StringComparison.OrdinalIgnoreCase))
            .OrderBy(n=>n,StringComparer.Ordinal).ToArray();
    void ControlNames(bool spent) {
        Require(ControlList().SequenceEqual(spent ? new[]{Lock,Owner} : new[]{Lock}));
    }
    string ControlPath(string name) => Path.Combine(location,name);
    void Start() {
        controls=location==root ? folders[""] : Chain(location);
        var current=ControlList();
        Require(current.Length==0 || current.SequenceEqual(new[]{Lock}));
        locked=FileHandle(ControlPath(Lock),true,true,4); // OPEN_ALWAYS, never truncate
        Require(locked.Length==0);
        lockId=Stamp(locked.SafeFileHandle,false,false);
        receiptId=Stamp(controls,true,false);
        ControlNames(false);
        Watch(root);
        if(location!=root) Watch(location);
    }
    void Watch(string directory) {
        // Asynchronous warning only. Repeat handle-based checks synchronously
        // before any handoff. Never treat silence here as an attestation.
        var watcher=Hold(new FileSystemWatcher(directory) {
            IncludeSubdirectories=true,NotifyFilter=NotifyFilters.FileName|NotifyFilters.DirectoryName|
                NotifyFilters.Security|NotifyFilters.Size|NotifyFilters.LastWrite|NotifyFilters.Attributes
        });
        void Changed(object sender,FileSystemEventArgs e) {
            if(directory!=location || (e.Name!=Lock && e.Name!=Owner)) lost.TrySetResult(true);
        }
        watcher.Created+=Changed;
        watcher.Deleted+=Changed;
        watcher.Changed+=Changed;
        watcher.Renamed+=(sender,e)=>lost.TrySetResult(true);
        watcher.Error+=(sender,e)=>lost.TrySetResult(true);
        watcher.EnableRaisingEvents=true;
    }
    static string ReadProof(FileStream f) {
        Require(f.Length>0 && f.Length<=1024);
        var b=new byte[f.Length];
        f.Position=0;
        for(int i=0;i<b.Length;) {
            int read=f.Read(b,i,b.Length-i);
            Require(read>0);
            i+=read;
        }
        Require(f.ReadByte()==-1);
        return Utf8.GetString(b);
    }
    static void Save(FileStream f,string text) {
        Require(f.Length==0);
        var bytes=Utf8.GetBytes(text);
        f.Write(bytes,0,bytes.Length);
        f.Flush(true);
        Require(ReadProof(f)==text);
    }
    string Seal(string nonce) {
        return Hash(Domain,request,expected,dataId,location,receiptId,lockId,Stamp(owner!.SafeFileHandle,false,false),nonce);
    }
    void Check() {
        Require(!disposed && !Lost.IsCompleted && expected==Measure() && lockId==Stamp(locked.SafeFileHandle,false,false) &&
            receiptId==Stamp(controls,true,false));
        ControlNames(owner!=null);
        if(owner==null) Require(locked.Length==0 && proof=="");
        else {
            var fields=proof.Split('\n');
            Require(fields.Length==3 && fields[0]==dataId && Hex(fields[1]) && fields[2]==Seal(fields[1]) &&
                ReadProof(locked)==proof && ReadProof(owner)==proof && Receipt==Hash(Utf8.GetBytes(proof)));
        }
        Require(!Lost.IsCompleted);
    }
    // Optional, untrusted measurement. Only the independent issuer may approve
    // a digest. Neither Acquire nor InspectStopped falls back to this routine.
    internal static string Capture(string root,string layout,string transaction,string[] members) {
        try {
            using var input=new Observe103(root,layout,transaction,members,null);
            input.Pin();
            if(input.ControlList().Length>0) {
                input.ControlNames(false);
                var existing=input.FileHandle(input.ControlPath(Lock),true);
                Require(existing.Length==0);
                Stamp(existing.SafeFileHandle,false,false);
            }
            var result=input.Measure();
            return result;
        } catch { throw Denied(); }
    }

    internal static Observe103 Acquire(string root,string layout,string transaction,string[] members,string expected,
                                      string? receiptRoot=null) {
        Observe103? current=null;
        try {
            Require(Hex(expected));
            current=new Observe103(root,layout,transaction,members,receiptRoot);
            current.Pin();
            current.expected=expected;
            Require(current.Measure()==expected);
            current.Start();
            current.Check();
            return current;
        } catch {
            current?.Dispose();
            throw Denied();
        }
    }
    internal string Recheck() {
        lock(gate) {
            try { Check(); return expected; }
            catch { lost.TrySetResult(true); throw Denied(); }
        }
    }
    internal void Consume() {
        lock(gate) {
            try {
                Require(owner==null);
                Check();
                owner=FileHandle(ControlPath(Owner),true,true,1); // CREATE_NEW
                var salt=new byte[32];
                using(var random=RandomNumberGenerator.Create()) random.GetBytes(salt);
                var nonce=Print(salt);
                proof=dataId+"\n"+nonce+"\n"+Seal(nonce);
                Save(owner,proof);
                Save(locked,proof);
                Receipt=Hash(Utf8.GetBytes(proof));
                Check();
            } catch { lost.TrySetResult(true); throw Denied(); }
        }
    }
    internal static string InspectStopped(string root,string layout,string transaction,string[] members,string expected,
        string? receiptRoot=null) => Inspect(root,layout,transaction,members,expected,receiptRoot,null);
    internal string InspectEarlier(string[] members,string expected,string receiptRoot) {
        lock(gate) {
            try {
                Check();
                Require(receiptRoot!=null && !receiptRoot.Equals(root,StringComparison.OrdinalIgnoreCase) &&
                    !receiptRoot.Equals(location,StringComparison.OrdinalIgnoreCase));
                var receipt=Inspect(root,layout,transaction,members,expected,receiptRoot,dataId);
                Check();
                return receipt;
            } catch { lost.TrySetResult(true); throw Denied(); }
        }
    }
    static string Inspect(string root,string layout,string transaction,string[] members,string expected,
                          string? receiptRoot,string? alreadyHeld) {
        try {
            Require(Hex(expected));
            using var item=new Observe103(root,layout,transaction,members,receiptRoot);
            item.expected=expected;
            if(item.location==root) {
                item.Pin();
                Require(item.Measure()==expected);
                item.controls=item.folders[""];
            } else item.controls=item.Chain(item.location);
            item.locked=item.FileHandle(item.ControlPath(Lock),true);
            item.owner=item.FileHandle(item.ControlPath(Owner),true);
            item.ControlNames(true);
            item.receiptId=Stamp(item.controls,true,false);
            item.lockId=Stamp(item.locked.SafeFileHandle,false,false);
            var proof=ReadProof(item.locked);
            var fields=proof.Split('\n');
            Require(fields.Length==3 && fields.All(x=>Hex(x)) && proof==ReadProof(item.owner));
            if(item.location!=root) {
                // The earlier tree may already have been exchanged. Verify
                // only its bound receipt, never bless the replacement tree.
                item.dataId=fields[0];
                if(alreadyHeld!=item.dataId) item.Exclude(item.dataId);
            }
            Require(fields[0]==item.dataId && fields[2]==item.Seal(fields[1]));
            return Hash(Utf8.GetBytes(proof));
        } catch { throw Denied(); }
    }
    public void Dispose() {
        lock(gate) {
            if(disposed) return;
            disposed=true;
            lost.TrySetResult(true);
            bool failed=false;
            while(held.Count!=0) {
                try { held.Pop().Dispose(); } catch { failed=true; }
            }
            if(failed) throw Denied();
        }
    }
}
#endif
