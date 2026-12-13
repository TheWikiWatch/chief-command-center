#if CHIEF_PAIR_ONLY && CHIEF_AUTHORITY_HOST
// Linked only by the independent host. Neither updater links this file.
// The host authenticates the desktop and keeps writer exclusion across the
// entire operation. No packet, desktop or file supplies this implementation.
using System;
using System.Collections.Generic;
using System.Threading;

namespace ChiefUpdater;

internal sealed partial class DurableWitness
{
    internal interface IStartupHost : IHost {
        // Derive from the retained live lease, verified offer, registration
        // and actual file bytes. Never accept these facts from the caller.
        Subject Inspect(string transaction);
        // Independently journal exactly this nonce's possible dispatch under
        // the same exclusion. Missing or uncertain acknowledgement ends use.
        void RecordPossibleDispatch(string transaction, string challenge, string intent);
    }

    internal sealed class Subject {
        internal readonly string Lease, Offer, Package, Desktop, Intent;
        internal Subject(string lease, string offer, string package, string desktop, string intent) {
            Need(Hex(lease) && Hex(offer) && Hex(package) && Hex(desktop) && (intent=="" || Hex(intent)));
            Lease=lease; Offer=offer; Package=package; Desktop=desktop; Intent=intent;
        }
        internal bool Matches(Subject current, string expectedIntent) =>
            current.Lease==Lease && current.Offer==Offer && current.Package==Package &&
            current.Desktop==Desktop && current.Intent==expectedIntent;
    }

    // One instance per authenticated connection. This object cannot be
    // recreated from a consumed nonce. Its loss requires fresh observation.
    internal sealed class StartupSession : ReceiptProtocol.IWitness, IDisposable {
        readonly DurableWitness holder;
        readonly IStartupHost observer;
        readonly Subject subject;
        readonly string tx, phase, nonce, head, registration;
        readonly Measurement data;
        string intent="";
        bool issued, consumed;
        int busy, closed;

        internal StartupSession(IStartupHost observer, string transaction, string phase) {
            holder=new DurableWitness(observer,transaction,false);
            this.observer=observer; tx=transaction; this.phase=phase;
            subject=observer.Inspect(tx);
            Need(subject.Intent=="");
            nonce=holder.IssueChallenge(phase);
            data=holder.Describe(phase,nonce);
            head=HexBytes(Hash(holder.LatestHead(tx)));
            registration=holder.With(j=>holder.Authorized(j).Proof);
            Verify();
        }

        void Verify() {
            Need(Volatile.Read(ref closed)==0);
            holder.With(j=>{
                var e=holder.Authorized(j);
                Need(e.Used==consumed && e.Nonce==nonce && e.Phase==phase &&
                    e.HeadDigest==head && e.Proof==registration && Hex(registration) &&
                    HexBytes(Hash(Wire(tx,e.Head)))==head && e.Evidence!=null &&
                    e.Evidence.Same(data) && Now()<data.ExpiresMs);
                // The possible-dispatch record is separate from the immutable
                // first-start observation. Recheck every other measured input.
                Need(subject.Matches(observer.Inspect(tx),intent));
                Need(data.Same(observer.Measure(tx,phase,nonce,head)));
                Need(subject.Matches(observer.Inspect(tx),intent));
                holder.Authorized(j);
                return true;
            });
            Need(Volatile.Read(ref closed)==0 && Now()<data.ExpiresMs);
        }

        T UnderLease<T>(Func<T> action) {
            if(Interlocked.CompareExchange(ref busy,1,0)!=0) {
                Dispose();
                throw new InvalidOperationException("Concurrent startup observation.");
            }
            try {
                Verify();
                var value=action();
                Verify();
                return value;
            } catch {
                Dispose();
                throw;
            } finally { Volatile.Write(ref busy,0); }
        }

        internal string Lease() => UnderLease(()=>subject.Lease);
        IReadOnlyDictionary<string,object> Ticket() =>
            new Dictionary<string,object>(StringComparer.Ordinal) {
                ["transaction"]=tx,["phase"]=phase,["challenge"]=nonce,["scope"]=data.Scope,
                ["observation"]=data.Observation,["issuedMs"]=data.IssuedMs,["expiresMs"]=data.ExpiresMs,
                ["connectors"]=data.Connectors
            };
        internal IReadOnlyDictionary<string,object> IssueChallenge() => UnderLease(()=>{
            Need(!issued && !consumed);
            issued=true;
            return Ticket();
        });
        internal IReadOnlyDictionary<string,object> RecheckChallenge(string transaction,string stage,string challenge) =>
            UnderLease(()=>{
                Need(issued && !consumed && transaction==tx && stage==phase && challenge==nonce);
                return Ticket();
            });
        public string ExpectedDigest(string transaction,string stage,string challenge) =>
            UnderLease(()=>{ Need(issued && !consumed && transaction==tx && stage==phase && challenge==nonce); return data.Digest; });
        public byte[] LatestHead(string transaction) => UnderLease(()=>{
            Need(issued && !consumed && transaction==tx);
            return holder.LatestHead(tx);
        });
        public bool UseChallengeOnce(string transaction,string stage,string challenge,string digest,
            string headDigest,string scope,string observation,long issuedMs,long expiresMs,string connectors) =>
            UnderLease(()=>{
                Need(issued && !consumed && transaction==tx && stage==phase && challenge==nonce);
                Need(holder.UseChallengeOnce(tx,phase,nonce,digest,headDigest,scope,observation,issuedMs,expiresMs,connectors));
                consumed=true;
                return true;
            });

        // Called only by the independent controller after its other admission
        // checks. This records uncertainty. It never authorizes a process.
        internal void MarkPossibleDispatch() => UnderLease(()=>{
            Need(consumed && intent=="");
            intent=Pin(string.Join("\0","chief.possible-dispatch.v1",tx,phase,nonce,registration,
                head,data.Digest,subject.Lease,subject.Offer,subject.Package,subject.Desktop));
            observer.RecordPossibleDispatch(tx,nonce,intent);
            return true;
        });

        // Return a fresh value snapshot. No further use of the single-use
        // challenge and no caller-supplied subject fields are possible here.
        internal IReadOnlyDictionary<string,object> Current(string challenge) => UnderLease(()=>{
            Need(consumed && challenge==nonce);
            return new Dictionary<string,object>(StringComparer.Ordinal) {
                ["transaction"]=tx,["phase"]=phase,["challenge"]=nonce,["digest"]=data.Digest,["headDigest"]=head,
                ["scope"]=data.Scope,["observation"]=data.Observation,["issuedMs"]=data.IssuedMs,
                ["expiresMs"]=data.ExpiresMs,["connectors"]=data.Connectors,["lease"]=subject.Lease,
                ["offer"]=subject.Offer,["packageHash"]=subject.Package,["desktopHash"]=subject.Desktop,
                ["dispatchRecorded"]=intent!=""
            };
        });

        public void Dispose() => Interlocked.Exchange(ref closed,1);
    }
}
#endif
