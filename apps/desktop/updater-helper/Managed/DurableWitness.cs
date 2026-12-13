#if CHIEF_PAIR_ONLY
// Run only on an independently controlled storage host. The desktop is never the host.
// No provider, authentication defaults, self-approval, launch path or packet parser here.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;
using Head = ChiefUpdater.AuthorityStore.Head;
using Files = ChiefUpdater.AuthorityStore.Files;

namespace ChiefUpdater;

internal sealed partial class DurableWitness : AuthorityStore.IWitness, ReceiptProtocol.IWitness
{
    // This boundary belongs to the independently authenticated storage operator.
    // Pin one root per owner and installation, beyond all app, archive and restore roots.
    // Recheck the live lease, caller, approval and measurements on every invocation.
    internal interface IHost
    {
        string Root { get; }
        string[] RestoreRoots { get; }
        string Owner { get; }
        string Installation { get; }
        void RequireCurrent(string transaction,bool returning);
        Window Authorize(string transaction,bool returning);
        Measurement Measure(string transaction,string phase,string challenge,string headDigest);
    }

    internal sealed class Window
    {
        internal readonly long Generation, ExpiresMs;
        internal readonly string Seal, PriorProof, Connectors;
        internal Window(long generation,long expiresMs,string seal,string priorProof,string connectors) {
            Need(connectors=="" || Hex(connectors));
            Connectors=connectors;
            Need(generation>0 && ValidTime(expiresMs) && (seal=="" || Hex(seal)) &&
                (priorProof=="" || Hex(priorProof)));
            Generation=generation; ExpiresMs=expiresMs; Seal=seal; PriorProof=priorProof;
        }
    }

    internal sealed class Measurement
    {
        internal readonly string Digest, Scope, Observation, Connectors;
        internal readonly long IssuedMs, ExpiresMs;
        internal Measurement(string digest,long issuedMs,long expiresMs,string scope,string observation,string connectors) {
            Need(Hex(observation) && (connectors=="" || Hex(connectors)));
            Observation=observation; Connectors=connectors;
            Need(Hex(digest) && Hex(scope) && ValidTime(issuedMs) && ValidTime(expiresMs) &&
                issuedMs<expiresMs);
            Digest=digest; IssuedMs=issuedMs; ExpiresMs=expiresMs; Scope=scope;
        }
        internal bool Same(Measurement m) => Digest==m.Digest && Scope==m.Scope &&
            Observation==m.Observation && Connectors==m.Connectors &&
            IssuedMs==m.IssuedMs && ExpiresMs==m.ExpiresMs;
    }

    static void Need(bool ok) {
        if(!ok) throw new InvalidOperationException("Independent custody unavailable. Hold for reconciliation.");
    }
    static readonly UTF8Encoding Text=new UTF8Encoding(false,true);
    static bool ValidTime(long n) => n>0 && n<=253402300799999L;
    static long Now() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
    static string D(long n) => n.ToString(CultureInfo.InvariantCulture);
    static long Number(string text) {
        Need(long.TryParse(text,NumberStyles.None,CultureInfo.InvariantCulture,out long n));
        Need(n>=0 && D(n)==text);
        return n;
    }
    static bool Hex(string s,int n=64) => s!=null && s.Length==n && s.Trim('0').Length!=0 &&
        Regex.IsMatch(s,@"\A[0-9a-f]+\z");
    static byte[] Hash(byte[] b) {
        using var h=SHA256.Create();
        return h.ComputeHash(b);
    }
    static string HexBytes(byte[] b) => BitConverter.ToString(b).Replace("-","").ToLowerInvariant();
    static string Pin(string s) => HexBytes(Hash(Text.GetBytes(s)));
    static string RandomId() {
        var bytes=new byte[32];
        using(var random=RandomNumberGenerator.Create()) random.GetBytes(bytes);
        string id=HexBytes(bytes);
        Need(Hex(id));
        return id;
    }

    // The storage host must also exclude unlisted aliases and nonlocal copies. The
    // pathname check supplements, and cannot establish, independent custody.
    static string DirectoryPath(string value,bool creating=false) {
        Need(Regex.IsMatch(value,@"\A[A-Za-z]:\\[^\\]") && Path.GetFullPath(value)==value &&
            value.IndexOf(':',2)==-1 && !value.EndsWith(@"\",StringComparison.Ordinal) &&
            new DriveInfo(value.Substring(0,3)).DriveType==DriveType.Fixed);
        string current=value.Substring(0,3);
        foreach(string part in value.Substring(3).Split('\\')) {
            Need(part.Length>0 && !part.EndsWith(".",StringComparison.Ordinal) &&
                !part.EndsWith(" ",StringComparison.Ordinal));
            current=Path.Combine(current,part);
            if(creating && current==value) break;
            var attr=File.GetAttributes(current);
            Need((attr & (FileAttributes.ReparsePoint|FileAttributes.Directory))==FileAttributes.Directory);
        }
        return value;
    }
    sealed class Location {
        internal readonly string Root, Binding;
        internal Location(IHost host,bool creating=false) {
            Root=DirectoryPath(host.Root,creating);
            string owner=host.Owner, install=host.Installation;
            Need(Hex(owner) && Hex(install) && owner!=install);
            string[] areas=(string[])host.RestoreRoots.Clone();
            Need(areas.Length>0 && areas.Length<=256);
            Array.Sort(areas,StringComparer.Ordinal);
            foreach(string area in areas) {
                string a=DirectoryPath(area)+@"\", b=Root+@"\";
                Need(!a.StartsWith(b,StringComparison.OrdinalIgnoreCase) &&
                     !b.StartsWith(a,StringComparison.OrdinalIgnoreCase));
            }
            Binding=Pin(String.Join("|",new[]{"chief.custody.location.v1",owner,install,Root}.Concat(areas)));
        }
    }

    // A fixed, private identity and two append-only files. Never truncate, heal, skip
    // or fall back to a shorter prefix. The exclusive journal handle is the CAS lock.
    sealed class Journal : IDisposable {
        const string Domain="chief.custody.journal.v2";
        const string OwnerFile="identity.bin", Events="events.bin", Index="chain.bin";
        readonly Files files;
        readonly FileStream events, chain;
        readonly string origin;
        readonly byte[] entropy;
        int sequence;
        string previous;
        internal readonly State State=new();

        [DllImport("kernel32.dll",ExactSpelling=true,SetLastError=true)]
        static extern bool GetFileInformationByHandleEx(SafeFileHandle file,int kind,[Out] byte[] data,uint size);
        static void Check(FileStream f,SecurityIdentifier sid) {
            var acl=f.GetAccessControl();
            var rules=acl.GetAccessRules(true,true,typeof(SecurityIdentifier));
            Need(acl.AreAccessRulesProtected && sid.Equals(acl.GetOwner(typeof(SecurityIdentifier))) &&
                rules.Count==1 && rules[0] is FileSystemAccessRule rule && !rule.IsInherited &&
                rule.AccessControlType==AccessControlType.Allow && rule.FileSystemRights==FileSystemRights.FullControl &&
                sid.Equals(rule.IdentityReference) && rule.InheritanceFlags==InheritanceFlags.None &&
                rule.PropagationFlags==PropagationFlags.None);
            byte[] info=new byte[24], streams=new byte[512], basic=new byte[40];
            var h=f.SafeFileHandle;
            Need(GetFileInformationByHandleEx(h,1,info,(uint)info.Length) &&
                BitConverter.ToUInt32(info,16)==1 && info[20]==0 && info[21]==0 &&
                GetFileInformationByHandleEx(h,0,basic,(uint)basic.Length) &&
                (BitConverter.ToUInt32(basic,32)&0x441440u)==0 &&
                GetFileInformationByHandleEx(h,7,streams,(uint)streams.Length) &&
                BitConverter.ToInt32(streams,0)==0 && BitConverter.ToInt32(streams,4)==14 &&
                Encoding.Unicode.GetString(streams,24,14)=="::$DATA");
        }
        static SecurityIdentifier User() {
            using var identity=WindowsIdentity.GetCurrent(TokenAccessLevels.Query);
            return identity.User ?? throw new InvalidOperationException();
        }
        static FileStream Open(string root,string name,bool creating) {
            string path=Path.Combine(root,name);
            if(!creating) Need((File.GetAttributes(path)&FileAttributes.ReparsePoint)==0);
            var sid=User();
            var acl=new FileSecurity();
            acl.SetOwner(sid);
            acl.SetAccessRuleProtection(true,false);
            acl.AddAccessRule(new FileSystemAccessRule(sid,FileSystemRights.FullControl,AccessControlType.Allow));
            var f=creating ? new FileStream(path,FileMode.CreateNew,FileSystemRights.Read|FileSystemRights.Write,
                        FileShare.None,4096,FileOptions.WriteThrough,acl)
                : new FileStream(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None,4096,FileOptions.WriteThrough);
            try { Check(f,sid); return f; }
            catch { f.Dispose(); throw; }
        }
        internal Journal(Location slot,long? initialize=null) {
            bool creating=initialize.HasValue;
            files=new Files(slot.Root,Domain,OwnerFile,Events,Index);
            try {
                if(creating) {
                    Need(files.Count()==0);
                    files.Append(0,files.Protect(0,slot.Binding+"|"+RandomId()));
                }
                string[] id=files.Read(0,out string identityPin).Split('|');
                Need(id.Length==2 && id[0]==slot.Binding && Hex(id[1]));
                origin=previous=identityPin;
                entropy=Hash(Text.GetBytes(Domain+"|"+origin));
                events=Open(slot.Root,Events,creating);
                chain=Open(slot.Root,Index,creating);
                Verify();
                if(creating) Append("origin",D(initialize!.Value));
                else {
                    Need(chain.Length>0 && chain.Length%32==0 && chain.Length/32<=int.MaxValue);
                    while(chain.Position<chain.Length) ReadOne();
                    Need(events.Position==events.Length && sequence>0);
                }
            } catch { Dispose(); throw; }
        }
        void Verify() {
            Need(files.Count()==3);
            files.Read(0,out string pin);
            Need(pin==origin);
            var user=User();
            Check(events,user); Check(chain,user);
        }
        static byte[] ReadExact(FileStream f,int n) {
            Need(n>0 && n<=8192);
            var b=new byte[n];
            for(int i=0;i<n;) {
                int got=f.Read(b,i,n-i);
                Need(got>0);
                i+=got;
            }
            return b;
        }
        void ReadOne() {
            var blob=ReadExact(events,BitConverter.ToInt32(ReadExact(events,4),0));
            var digest=Hash(blob);
            Need(digest.SequenceEqual(ReadExact(chain,32)));
            string text=Text.GetString(ProtectedData.Unprotect(blob,entropy,DataProtectionScope.CurrentUser));
            string[] parts=text.Split('|');
            Need(parts.Length>=5 && parts[0]==D(sequence) && parts[1]==previous);
            State.Apply(Number(parts[2]),parts.Skip(3).ToArray());
            previous=HexBytes(digest);
            sequence=checked(sequence+1);
        }
        internal void Append(params string[] row) {
            Verify();
            Need(events.Position==events.Length && chain.Position==chain.Length && sequence<int.MaxValue);
            long at=Now();
            State.Validate(at,row);
            string plain=String.Join("|",D(sequence),previous,D(at),String.Join("|",row));
            var blob=ProtectedData.Protect(Text.GetBytes(plain),entropy,DataProtectionScope.CurrentUser);
            Need(blob.Length>0 && blob.Length<=8192);
            byte[] length=BitConverter.GetBytes(blob.Length), digest=Hash(blob);
            long e=events.Length,c=chain.Length;
            events.Write(length,0,length.Length);
            events.Write(blob,0,blob.Length);
            events.Flush(true);
            chain.Write(digest,0,digest.Length);
            chain.Flush(true);
            events.Position=e; chain.Position=c;
            ReadOne();
            Need(previous==HexBytes(digest) && events.Position==events.Length && chain.Position==chain.Length);
            Verify();
        }
        public void Dispose() {
            try { chain?.Dispose(); }
            finally { try { events?.Dispose(); } finally { files.Dispose(); } }
        }
    }

    sealed class Entry {
        internal readonly Window Window;
        internal Head Head;
        internal string Proof="", Nonce="", Phase="", HeadDigest="";
        internal bool Revoked, Used;
        internal Measurement? Evidence;
        internal Entry(Window w,long floor) {
            Window=w;
            Head=new Head(floor,"clear","","","","");
        }
    }

    static byte[] Wire(string tx,Head h) {
        Need(h.Phase=="spent");
        return Text.GetBytes("chief.receipt.head.v1\ntransaction="+tx+"\ngeneration="+D(h.Generation)+
            "\nphase=spent\nseal="+h.Seal+"\nreservation="+h.Reservation+
            "\nintent="+h.Intent+"\nspend="+h.Spend+"\n");
    }

    sealed class State {
        long floor, lastMs;
        string active="";
        readonly Dictionary<string,Entry> entries=new(StringComparer.Ordinal);
        readonly HashSet<string> nonces=new(StringComparer.Ordinal);

        internal Entry Find(string key) => entries[key];
        internal void Current(string key) {
            var item=Find(key);
            long now=Now();
            Need(active==key && !item.Revoked && now>=lastMs && now<item.Window.ExpiresMs);
        }
        internal void Validate(long at,string[] row) => Transition(at,row);
        internal void Apply(long at,string[] row) { Transition(at,row)(); lastMs=at; }
        Action Transition(long at,string[] p) {
            Need(ValidTime(at) && at>=lastMs && at<=Now() && p.Length>=2);
            if(lastMs==0) {
                Need(p.Length==2 && p[0]=="origin");
                long start=Number(p[1]);
                return ()=>floor=start;
            }
            string key=p[1];
            Need(key.Length==33 && Hex(key.Substring(0,32),32) && (key[32]=='R' || key[32]=='F'));
            bool back=key[32]=='R';
            if(p[0]=="prepare") {
                Need(p.Length==7 && !entries.ContainsKey(key));
                var window=new Window(Number(p[2]),Number(p[3]),p[4],p[5],p[6]);
                Need(window.Generation>floor && at<window.ExpiresMs);
                if(back) {
                    Need(active==key.Substring(0,32)+"F");
                    var prior=Find(active);
                    Need(prior.Head.Phase=="spent" && Hex(prior.Proof) && prior.Proof==window.PriorProof &&
                        prior.Head.Seal!=window.Seal && prior.Window.Connectors==window.Connectors);
                } else {
                    Need(window.PriorProof=="");
                    if(active!="") {
                        var last=Find(active);
                        Need(last.Revoked && last.Head.Phase!="claiming" &&
                             (last.Head.Phase!="spent" || Hex(last.Proof)));
                    }
                }
                return ()=> {
                    entries.Add(key,new Entry(window,floor));
                    floor=window.Generation;
                    active=key;
                };
            }
            var item=Find(key);
            Need(key==active && !item.Revoked);
            if(p[0]=="revoke") {
                Need(p.Length==2);
                return ()=>item.Revoked=true;
            }
            Need(at<item.Window.ExpiresMs);
            switch(p[0]) {
                case "advance": {
                    Need(p.Length==8);
                    var h=new Head(Number(p[2]),p[3],p[4],p[5],p[6],p[7]);
                    Need(item.Head.Accepts(h) && h.Generation==item.Window.Generation &&
                        (item.Window.Seal=="" || h.Seal==item.Window.Seal));
                    if(back) Need(h.Seal!=Find(key.Substring(0,32)+"F").Head.Seal);
                    return ()=>item.Head=h;
                }
                case "record":
                    Need(p.Length==3 && Hex(p[2]) && item.Head.Phase=="spent" && item.Proof=="" &&
                        item.Window.PriorProof!=p[2]);
                    return ()=>item.Proof=p[2];
                case "challenge": {
                    Need(!back && p.Length==11 && item.Head.Phase=="spent" && Hex(item.Proof) &&
                        (p[2]=="prepared" || p[2]=="healthy") && !(item.Phase=="healthy" && p[2]=="prepared") &&
                        Hex(p[3]) && !nonces.Contains(p[3]) &&
                        (item.Evidence==null || item.Used || item.Evidence.ExpiresMs<=at));
                    var measurement=new Measurement(p[4],Number(p[5]),Number(p[6]),p[7],p[8],p[9]);
                    Need(measurement.Connectors==item.Window.Connectors);
                    Need(measurement.IssuedMs<=at && at<measurement.ExpiresMs &&
                        measurement.ExpiresMs<=item.Window.ExpiresMs &&
                        p[10]==HexBytes(Hash(Wire(key.Substring(0,32),item.Head))));
                    return ()=> {
                        item.Phase=p[2]; item.Nonce=p[3]; item.Used=false; nonces.Add(p[3]);
                        item.Evidence=measurement; item.HeadDigest=p[10];
                    };
                }
                case "use":
                    Need(p.Length==6 && !item.Used && item.Evidence!=null && item.Phase==p[2] &&
                        item.Nonce==p[3] && item.Evidence.Digest==p[4] && item.HeadDigest==p[5] &&
                        at<item.Evidence.ExpiresMs);
                    return ()=>item.Used=true;
                default: throw new InvalidOperationException("Unexpected custody record.");
            }
        }
    }

    readonly IHost host;
    readonly Location location;
    readonly string transaction,key;
    readonly bool returning;

    // Provision only once, by a trusted independent operator. An empty/missing or
    // interrupted account is not recoverable by calling the constructor or Latest().
    internal static void Provision(IHost host,long highWater) {
        Need(highWater>=0 && highWater<long.MaxValue);
        var location=new Location(host,true);
        Files.Create(location.Root);
        Need(new Location(host).Binding==location.Binding);
        using var init=new Journal(location,highWater);
    }
    internal DurableWitness(IHost host,string transaction,bool returning) {
        Need(Hex(transaction,32));
        this.host=host; this.transaction=transaction; this.returning=returning;
        key=transaction+(returning?"R":"F");
        location=new Location(host);
        Check();
    }
    void Check() {
        host.RequireCurrent(transaction,returning);
        Need(new Location(host).Binding==location.Binding);
    }
    T With<T>(Func<Journal,T> action) {
        Check();
        using var journal=new Journal(location);
        Check();
        var result=action(journal);
        Check();
        return result;
    }
    Entry Authorized(Journal journal,string expectedSeal="") {
        var e=journal.State.Find(key);
        var approval=host.Authorize(transaction,returning);
        string seal=expectedSeal==""?e.Head.Seal:expectedSeal;
        Need(approval.Generation==e.Window.Generation && approval.ExpiresMs==e.Window.ExpiresMs &&
            approval.PriorProof==e.Window.PriorProof && approval.Connectors==e.Window.Connectors && Hex(seal) && approval.Seal==seal);
        journal.State.Current(key);
        return e;
    }
    internal void Prepare() => With(journal=> {
        var w=host.Authorize(transaction,returning);
        Check();
        journal.Append("prepare",key,D(w.Generation),D(w.ExpiresMs),w.Seal,w.PriorProof,w.Connectors);
        return true;
    });
    public Head Latest() => With(journal=>journal.State.Find(key).Head);
    public void RequireActive(Head expected,string connectors) => With(journal=> {
        var e=Authorized(journal);
        Need(e.Head.Same(expected) && e.Window.Connectors==connectors);
        return true;
    });
    public void CompareExchange(Head expected,Head next) => With(journal=> {
        Entry e=Authorized(journal,next.Seal);
        Need(e.Head.Same(expected) && expected.Accepts(next));
        Check();
        journal.Append("advance",key,D(next.Generation),next.Phase,next.Seal,next.Reservation,next.Intent,next.Spend);
        Need(Authorized(journal).Head.Same(next));
        return true;
    });
    internal void Record(string commitment) => With(journal=> {
        Authorized(journal);
        Check();
        journal.Append("record",key,commitment);
        Need(Authorized(journal).Proof==commitment);
        return true;
    });
    internal bool Recorded(string commitment) => With(journal=>
        Hex(commitment) && journal.State.Find(key).Proof==commitment);
    internal void Revoke() => With(journal=> {
        journal.Append("revoke",key);
        return true;
    });

    internal string IssueChallenge(string phase) => With(journal=> {
        Need(!returning && (phase=="prepared" || phase=="healthy"));
        Entry e=Authorized(journal);
        Need(Hex(e.Proof) && (e.Evidence==null || e.Used || Now()>=e.Evidence.ExpiresMs) &&
            (e.Phase!="healthy" || phase=="healthy"));
        string head=HexBytes(Hash(Wire(transaction,e.Head))), nonce=RandomId();
        var measurement=host.Measure(transaction,phase,nonce,head);
        Authorized(journal);
        Check();
        journal.Append("challenge",key,phase,nonce,measurement.Digest,D(measurement.IssuedMs),
            D(measurement.ExpiresMs),measurement.Scope,measurement.Observation,measurement.Connectors,head);
        Need(e.Nonce==nonce && Now()<measurement.ExpiresMs);
        return nonce;
    });
    Measurement Active(Journal journal,string tx,string phase,string nonce) {
        Need(tx==transaction && !returning && Hex(nonce));
        var e=Authorized(journal);
        Need(!e.Used && e.Nonce==nonce && e.Phase==phase && e.Evidence!=null && Now()<e.Evidence.ExpiresMs);
        var current=host.Measure(tx,phase,nonce,e.HeadDigest);
        Need(e.Evidence!.Same(current) && Now()<current.ExpiresMs);
        Authorized(journal);
        return current;
    }
    internal Measurement Describe(string phase,string challenge) =>
        With(journal=>Active(journal,transaction,phase,challenge));
    internal string Scope(string phase,string challenge) => Describe(phase,challenge).Scope;
    public string ExpectedDigest(string tx,string phase,string challenge) =>
        With(journal=>Active(journal,tx,phase,challenge).Digest);
    public byte[] LatestHead(string tx) => With(journal=> {
        var e=Authorized(journal);
        Need(tx==transaction && !returning && Hex(e.Proof));
        return Wire(transaction,e.Head);
    });
    public bool UseChallengeOnce(string tx,string phase,string nonce,string digest,string headDigest,
        string scope,string observation,long issuedMs,long expiresMs,string connectors) =>
        With(journal=> {
            var m=Active(journal,tx,phase,nonce);
            Need(m.Digest==digest && journal.State.Find(key).HeadDigest==headDigest &&
                m.Scope==scope && m.Observation==observation && m.IssuedMs==issuedMs &&
                m.ExpiresMs==expiresMs && m.Connectors==connectors);
            Check();
            journal.Append("use",key,phase,nonce,digest,headDigest);
            Need(Authorized(journal).Used && Now()<m.ExpiresMs);
            return true;
        });
}
#endif
