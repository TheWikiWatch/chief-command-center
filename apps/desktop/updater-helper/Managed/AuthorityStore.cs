#if CHIEF_PAIR_ONLY
// Only the authenticated controller may construct this adapter. No issuer, entry point,
// trust source, default reservation or external data parser is provided by this file.
using System;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32.SafeHandles;
using Measurement = ChiefUpdater.Reservation.Measurement;
using Observation = ChiefUpdater.PairedRegistration.Observation;

namespace ChiefUpdater;

internal sealed class AuthorityStore : Reservation.ILocal, Reservation.IAuthority, IDisposable
{
    // Latest must be fresh, authenticated and independent of local files. No missing-head
    // fallback. CompareExchange returns only after durable commit of this exact transition.
    internal interface IWitness
    {
        // Latest is historical. RequireActive additionally enforces current custody and permission mode.
        Head Latest();
        void RequireActive(Head expected, string connectors);
        void CompareExchange(Head expected, Head next);
    }

    internal sealed class Head
    {
        internal readonly long Generation;
        internal readonly string Phase, Seal, Reservation, Intent, Spend;
        internal Head(long generation,string phase,string seal,string reservation,string intent,string spend) {
            Generation=generation; Phase=phase; Seal=seal; Reservation=reservation;
            Intent=intent; Spend=spend;
            Need(generation>=0 && (phase=="clear"
                ? seal=="" && reservation=="" && intent=="" && spend==""
                : generation>0 && Hex(seal) && Hex(reservation) && (phase=="reserved"
                    ? intent=="" && spend==""
                    : (phase=="claiming" || phase=="spent") && Hex(intent) && Hex(spend))));
        }
        internal bool Same(Head other) => other!=null && Generation==other.Generation &&
            Phase==other.Phase && Seal==other.Seal && Reservation==other.Reservation &&
            Intent==other.Intent && Spend==other.Spend;
        internal bool Accepts(Head next) => Phase=="clear"
            ? next.Phase=="reserved" && next.Generation>Generation
            : next.Generation==Generation && next.Seal==Seal && next.Reservation==Reservation &&
              ((Phase=="reserved" && next.Phase=="claiming") ||
               (Phase=="claiming" && next.Phase=="spent" && next.Intent==Intent && next.Spend==Spend));
    }

    internal sealed class Snapshot
    {
        internal readonly string Status, Seal, Intent;
        internal readonly long Generation;
        readonly Head? observed;
        internal Head Witness => observed ?? throw new InvalidOperationException("Unverified observation.");
        internal readonly string Facts;
        internal Snapshot(string status, Head head, string facts="") {
            Status=status; Generation=head.Generation; Seal=head.Seal; Intent=head.Intent;
            observed=head; Facts=facts;
        }
        internal Snapshot(string status,long generation=0,string seal="") {
            Need(status=="held" || status=="interrupted-issue");
            Status=status; Generation=generation; Seal=seal; Intent=""; Facts="";
        }
    }

    static void Need(bool value) {
        if(!value) throw new InvalidOperationException("Reservation unavailable. Reconcile independently.");
    }
    static bool Hex(string h) => h!=null && h.Length==64 && h.Trim('0').Length!=0 &&
        Regex.IsMatch(h,@"\A[a-f0-9]+\z");
    static string Decimal(long n) => n.ToString(CultureInfo.InvariantCulture);
    static long Number(string s) {
        long n=long.Parse(s,NumberStyles.None,CultureInfo.InvariantCulture);
        Need(n>0 && Decimal(n)==s);
        return n;
    }
    static string Nonce() {
        byte[] value=new byte[32];
        using(var random=RandomNumberGenerator.Create()) random.GetBytes(value);
        return HexBytes(value);
    }
    static string HexBytes(byte[] value) =>
        BitConverter.ToString(value).Replace("-","").ToLowerInvariant();
    static byte[] Digest(byte[] bytes) {
        using var sha=SHA256.Create();
        return sha.ComputeHash(bytes);
    }
    internal static string Pin(byte[] bytes) => HexBytes(Digest(bytes));
    static readonly UTF8Encoding Text=new UTF8Encoding(false,true);

    // Fixed, short, current-user records. Bind each encrypted blob to this folder's
    // actual identity, path, purpose and SID. A restored copy needs independent recovery.
    internal sealed class Files : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Attributes {
            internal int Size;
            internal IntPtr Descriptor;
            internal int InheritHandle;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Info {
            internal uint Flags, C1, C2, A1, A2, W1, W2, Volume, High, Low, Links, IndexHigh, IndexLow;
        }
        [DllImport("kernel32.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
        static extern bool CreateDirectoryW(string path,ref Attributes attributes);
        [DllImport("kernel32.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
        static extern SafeFileHandle CreateFileW(string path,uint access,uint sharing,IntPtr sa,
            uint create,uint attributes,IntPtr template);
        [DllImport("kernel32.dll", ExactSpelling=true)]
        static extern bool GetFileInformationByHandle(SafeFileHandle handle,out Info data);
        [DllImport("kernel32.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
        static extern uint GetFinalPathNameByHandleW(SafeFileHandle handle,StringBuilder name,uint size,uint flags);

        readonly string root, purpose;
        readonly SafeFileHandle handle;
        readonly SecurityIdentifier sid;
        readonly string[] names;
        static SecurityIdentifier User() {
            using var user=WindowsIdentity.GetCurrent(TokenAccessLevels.Query);
            return user.User ?? throw new InvalidOperationException();
        }
        static void Local(string dir) {
            Need(Regex.IsMatch(dir,@"\A[A-Za-z]:\\") && dir.IndexOf(':',2)<0 &&
                dir.Length>3 && dir.Length<=221 && Path.GetFullPath(dir)==dir &&
                !dir.EndsWith(@"\",StringComparison.Ordinal) &&
                new DriveInfo(dir.Substring(0,3)).DriveType==DriveType.Fixed);
            foreach(string component in dir.Substring(3).Split('\\'))
                Need(component.Length>0 && !component.EndsWith(".",StringComparison.Ordinal) &&
                    !component.EndsWith(" ",StringComparison.Ordinal));
        }
        static void Chain(string dir) {
            var current=new DirectoryInfo(dir);
            if(current.Parent!=null) Chain(current.Parent.FullName);
            Need(current.Exists && (current.Attributes&FileAttributes.ReparsePoint)==0);
        }
        static void Exact(FileSystemSecurity security,SecurityIdentifier owner,InheritanceFlags flags) {
            var rules=security.GetAccessRules(true,true,typeof(SecurityIdentifier));
            Need(security.AreAccessRulesProtected && owner.Equals(security.GetOwner(typeof(SecurityIdentifier))) &&
                rules.Count==1 && rules[0] is FileSystemAccessRule rule && !rule.IsInherited &&
                owner.Equals(rule.IdentityReference) && rule.AccessControlType==AccessControlType.Allow &&
                rule.FileSystemRights==FileSystemRights.FullControl && rule.InheritanceFlags==flags &&
                rule.PropagationFlags==PropagationFlags.None);
        }
        const InheritanceFlags Inherit=InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
        static void Apply(FileSystemSecurity acl,SecurityIdentifier identity,InheritanceFlags flags) {
            acl.SetAccessRuleProtection(true,false);
            acl.SetOwner(identity);
            var rule=new FileSystemAccessRule(identity,FileSystemRights.FullControl,flags,
                                              PropagationFlags.None,AccessControlType.Allow);
            if(acl is DirectorySecurity directory) directory.AddAccessRule(rule);
            else ((FileSecurity)acl).AddAccessRule(rule);
        }
        internal static void Create(string dir) {
            Local(dir);
            Chain(Path.GetDirectoryName(dir)!);
            var acl=new DirectorySecurity();
            Apply(acl,User(),Inherit);
            var pin=GCHandle.Alloc(acl.GetSecurityDescriptorBinaryForm(),GCHandleType.Pinned);
            try {
                var sa=new Attributes {Size=Marshal.SizeOf(typeof(Attributes)), Descriptor=pin.AddrOfPinnedObject()};
                Need(CreateDirectoryW(dir,ref sa));
            } finally { pin.Free(); }
        }
        static Info Identify(SafeFileHandle h,string path,bool folder) {
            var name=new StringBuilder(512);
            uint len=GetFinalPathNameByHandleW(h,name,(uint)name.Capacity,0);
            Need(len>0 && len<name.Capacity &&
                String.Equals(name.ToString(),@"\\?\"+path,StringComparison.OrdinalIgnoreCase));
            Need(GetFileInformationByHandle(h,out var info));
            Need((info.Flags & (uint)FileAttributes.ReparsePoint)==0 &&
                ((info.Flags & (uint)FileAttributes.Directory)!=0)==folder &&
                (folder || info.Links==1) && (info.IndexHigh!=0 || info.IndexLow!=0));
            return info;
        }
        internal Files(string dir,string role,params string[] allowed) {
            Local(dir); Chain(dir);
            root=dir; sid=User(); names=(string[])allowed.Clone();
            // FILE_READ_ATTRIBUTES, no sharing for deletion, OPEN_EXISTING, backup semantics,
            // open the directory's own entry. No backup privilege or ACL override.
            handle=CreateFileW(dir,0x80,3,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
            try {
                Need(!handle.IsInvalid);
                var info=Identify(handle,dir,true);
                purpose=String.Join("|","chief.reservation.store.v1",role,sid.Value,root,
                    Decimal(info.Volume),Decimal(info.IndexHigh),Decimal(info.IndexLow));
                Count();
            } catch { handle.Dispose(); throw; }
        }
        internal int Count() {
            Need(!handle.IsClosed && sid.Equals(User()));
            Chain(root);
            Identify(handle,root,true);
            Exact(Directory.GetAccessControl(root,AccessControlSections.Owner|AccessControlSections.Access),sid,Inherit);
            string[] found=Directory.GetFileSystemEntries(root);
            Need(found.Length<=names.Length && names.Take(found.Length).All(f =>
                found.Contains(Path.Combine(root,f),StringComparer.Ordinal)));
            // The only acceptable absence is ERROR_FILE_NOT_FOUND. A hidden record, a
            // denied file or a renamed parent must never look like a clean start.
            foreach(string absent in names.Skip(found.Length)) {
                try { File.GetAttributes(Path.Combine(root,absent)); }
                catch(FileNotFoundException) { continue; }
                throw new InvalidOperationException();
            }
            return found.Length;
        }
        string PathAt(int index) => Path.Combine(root,names[index]);
        byte[] Purpose(int index) => Digest(Text.GetBytes(purpose+"|"+names[index]));
        internal byte[] Protect(int index,string record) {
            Need(record.Length>0 && record.Length<2048);
            return ProtectedData.Protect(Text.GetBytes(record),Purpose(index),DataProtectionScope.CurrentUser);
        }
        void Check(FileStream stream,int index) {
            Identify(stream.SafeFileHandle,PathAt(index),false);
            Exact(stream.GetAccessControl(),sid,InheritanceFlags.None);
        }
        internal void Append(int index,byte[] encrypted) {
            Need(Count()==index && encrypted.Length>0 && encrypted.Length<=8192);
            var acl=new FileSecurity();
            Apply(acl,sid,InheritanceFlags.None);
            using(var dest=new FileStream(PathAt(index),FileMode.CreateNew,
                FileSystemRights.Read|FileSystemRights.Write,FileShare.None,4096,FileOptions.WriteThrough,acl)) {
                Check(dest,index);
                dest.Write(encrypted,0,encrypted.Length);
                dest.Flush(true);
                Check(dest,index);
            }
            Read(index,out string digest);
            Need(digest==Pin(encrypted));
        }
        internal string Read(int index,out string digest) {
            Need(Count()>index && (File.GetAttributes(PathAt(index))&FileAttributes.ReparsePoint)==0);
            using var file=new FileStream(PathAt(index),FileMode.Open,FileAccess.Read,FileShare.Read);
            Check(file,index);
            Need(file.Length>0 && file.Length<=8192);
            byte[] buf=new byte[checked((int)file.Length)];
            for(int start=0; start<buf.Length;) {
                int n=file.Read(buf,start,buf.Length-start); Need(n>0); start+=n;
            }
            Need(file.ReadByte()==-1);
            Check(file,index);
            digest=Pin(buf);
            return Text.GetString(ProtectedData.Unprotect(buf,Purpose(index),DataProtectionScope.CurrentUser));
        }
        public void Dispose() => handle.Dispose();
    }

    readonly Files local;
    readonly IWitness witness;
    readonly Func<string,Measurement> observe;
    Head? claimed;
    static Files Records(string path) => new Files(path,"local","reserved.bin","spend.bin");
    internal static void CreateRoot(string root) {
        Files.Create(root);
        using var files=Records(root);
        Need(files.Count()==0);
    }
    internal AuthorityStore(string root,IWitness witness,Func<string,Measurement> observe) {
        this.witness=witness ?? throw new ArgumentNullException(nameof(witness));
        this.observe=observe ?? throw new ArgumentNullException(nameof(observe));
        local=Records(root);
    }
    public void Dispose() => local.Dispose();

    // Only the observer can assert these measurements. Copy before publishing the seal.
    static string Facts(Measurement m) {
        string[] fields={m.Account,m.Identity,m.Signer,m.SecurityFloor,m.Lease,m.Roster,
            m.PreviousRoutes,m.ProposedRoutes,m.Schedule,m.ProfileAndMedia,m.EarlierRecovery};
        Need(ExactAccess.Matches(m) && m.TrustedIssuer && m.Generation>0 && m.Expires>DateTime.UtcNow.Ticks &&
            m.Expires<=DateTime.MaxValue.Ticks && fields.All(Hex) &&
            (m.LaterRecovery=="" || (Hex(m.LaterRecovery) && m.EarlierRecovery!=m.LaterRecovery)));
        string facts = String.Join("|","chief.authority.facts.v1",Decimal(m.Generation),
            Decimal(m.Expires),String.Join("|",fields),m.LaterRecovery);
        if (m.Connection != null)
            facts = String.Join("|","chief.authority.exact.v2",facts,m.Connection.Commitment);
        return Pin(Text.GetBytes(facts));
    }
    Measurement Observe(string nonce) {
        Need(Hex(nonce));
        var src=observe(nonce);
        var m=new Measurement {
            Challenge=src.Challenge,Seal=src.Seal,Generation=src.Generation,Expires=src.Expires,
            EmptyOnBoth=src.EmptyOnBoth,TrustedIssuer=src.TrustedIssuer,Connection=src.Connection,
            Account=src.Account,Identity=src.Identity,Signer=src.Signer,SecurityFloor=src.SecurityFloor,
            Lease=src.Lease,Roster=src.Roster,PreviousRoutes=src.PreviousRoutes,ProposedRoutes=src.ProposedRoutes,
            Schedule=src.Schedule,ProfileAndMedia=src.ProfileAndMedia,EarlierRecovery=src.EarlierRecovery,
            LaterRecovery=src.LaterRecovery,AccessScope=src.AccessScope,AccessObservation=src.AccessObservation
        };
        Need(m.Challenge==nonce);
        return m;
    }
    static string Spend(Head h) =>
        Spend(h.Generation,h.Seal,h.Reservation,h.Intent);
    static string Spend(long generation,string seal,string reservation,string intent) =>
        String.Join("|","spend.v1",Decimal(generation),seal,reservation,intent);
    void Exchange(Head old, Head next) {
        Need(old.Accepts(next));
        witness.CompareExchange(old,next);
        Need(next.Same(witness.Latest()));
    }

    // May run only in a separately authenticated issuance step. No read ever calls this.
    internal string Issue(Observation state,string nonce) {
        Head current=witness.Latest();
        Need(current.Phase=="clear" && local.Count()==0 && state.Challenge==nonce);
        var m=Observe(nonce);
        Need(m.Generation>current.Generation);
        string seal=Reservation.Commitment(state,m);
        Need(m.Seal=="" || m.Seal==seal);
        string record=String.Join("|","reserved.v1",Decimal(m.Generation),Decimal(m.Expires),seal,Facts(m));
        byte[] bytes=local.Protect(0,record);
        var next=new Head(m.Generation,"reserved",seal,Pin(bytes),"","");
        local.Append(0,bytes);
        Exchange(current,next);
        RequireCurrent(seal,m.Generation,"");
        return seal;
    }

    Snapshot Read() {
        var head=witness.Latest();
        int count=local.Count();
        Snapshot result;
        if(count==0) {
            Need(head.Phase=="clear");
            result=new Snapshot("clear",head);
        } else {
            string[] record=local.Read(0,out string reservation).Split('|');
            Need(record.Length==5 && record[0]=="reserved.v1" && Hex(record[3]) && Hex(record[4]));
            long epoch=Number(record[1]),expires=Number(record[2]);
            Need(expires<=DateTime.MaxValue.Ticks);
            if(head.Phase=="clear") {
                Need(count==1 && epoch>head.Generation);
                result=new Snapshot("interrupted-issue",epoch,record[3]);
            } else {
                Need(head.Generation==epoch && head.Seal==record[3] && head.Reservation==reservation);
                if(head.Phase=="reserved") {
                    Need(count==1);
                    result=new Snapshot(expires>DateTime.UtcNow.Ticks?"reserved":"expired",head,record[4]);
                } else {
                    Need(head.Phase=="claiming" || (head.Phase=="spent" && count==2));
                    if(count==2) Need(local.Read(1,out string spend)==Spend(head) && spend==head.Spend);
                    result=new Snapshot(head.Phase=="claiming"?"interrupted-spend":"spent",head,record[4]);
                }
            }
        }
        Need(local.Count()==count && head.Same(witness.Latest()));
        return result;
    }
    static Snapshot Held() => new Snapshot("held");
    // Advisory only, including on a clean read. Never complete a pending operation here.
    internal Snapshot InspectOnly() {
        try { return Read(); } catch(Exception) { return Held(); }
    }
    internal static Snapshot InspectOnly(string root,IWitness witness) {
        try {
            using var store=new AuthorityStore(root,witness,_=>throw new InvalidOperationException());
            return store.InspectOnly();
        } catch(Exception) { return Held(); }
    }
    Snapshot Match(string seal,long generation,string intent,bool pending=false) {
        var record=Read();
        Need(record.Status==(pending?"interrupted-spend":intent==""?"reserved":"spent") &&
            record.Generation==generation && record.Seal==seal && record.Intent==intent);
        return record;
    }
    Measurement Authenticate(Snapshot current,string nonce) {
        var m=Observe(nonce);
        Need(Facts(m)==current.Facts && m.Generation==current.Generation &&
            (m.Seal=="" || m.Seal==current.Seal));
        var again=Read();
        Need(again.Status==current.Status && current.Witness.Same(again.Witness) &&
            m.Expires>DateTime.UtcNow.Ticks);
        witness.RequireActive(current.Witness, m.Connection?.Inventory ?? "");
        Need(m.Expires>DateTime.UtcNow.Ticks);
        m.Seal=current.Seal;
        return m;
    }
    public Measurement Inspect(string nonce) {
        Snapshot current=Read();
        Need(current.Status=="reserved" || current.Status=="spent");
        return Authenticate(current,nonce);
    }
    public void RequireReserved(string seal,long generation,string expectedIntent) =>
        Match(seal,generation,expectedIntent);
    public void RequireCurrent(string seal,long generation,string expectedIntent) =>
        Authenticate(Match(seal,generation,expectedIntent),Nonce());

    public void RecordOnce(string seal,long generation,string intent) {
        Need(Hex(intent));
        var current=Match(seal,generation,"");
        Authenticate(current,Nonce());
        var h=current.Witness;
        byte[] spend=local.Protect(1,Spend(generation,seal,h.Reservation,intent));
        var next=new Head(generation,"claiming",seal,h.Reservation,intent,Pin(spend));
        // Fence the intent before any local write. A lost reply, missing file or crash
        // from this point never reopens the reservation, even after local rollback.
        Exchange(h,next);
        local.Append(1,spend);
        Need(next.Same(Match(seal,generation,intent,true).Witness));
        Need(Interlocked.CompareExchange(ref claimed,next,null)==null);
    }
    public void ConsumeOnce(string seal,long generation,string intent) {
        Head? claim=Interlocked.Exchange(ref claimed,null);
        var pending=Match(seal,generation,intent,true);
        Need(pending.Witness.Same(claim!) && local.Count()==2);
        Authenticate(pending,Nonce());
        Exchange(pending.Witness,new Head(generation,"spent",seal,
            pending.Witness.Reservation,intent,pending.Witness.Spend));
        RequireCurrent(seal,generation,intent);
    }
}
#endif
