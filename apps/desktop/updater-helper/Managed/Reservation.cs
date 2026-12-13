#if CHIEF_PAIR_ONLY
// For an in-process authenticated custodian only. No external input parser, ambient defaults,
// signing, launch or registration capability. The diagnostic app never instantiates this.
using System;
using System.IO;
using System.Text;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Phase = ChiefUpdater.PairedRegistration.Phase;
using State = ChiefUpdater.PairedRegistration.Observation;

namespace ChiefUpdater;

internal sealed class Reservation : PairedRegistration.ICustody
{
    // A trusted authority must measure the complete roster before signing a reservation.
    // Existence of a settings file or an empty list supplied by the applicant cannot certify it.
    internal sealed class Measurement
    {
        internal long Generation, Expires;
        internal ExactAccess? Connection;
        internal string AccessScope="", AccessObservation="";
        internal bool EmptyOnBoth = false, TrustedIssuer = false;
        internal string Account="", Identity="", Signer="", SecurityFloor="", Lease="", Roster="";
        internal string PreviousRoutes="", ProposedRoutes="", Schedule="", ProfileAndMedia="";
        internal string EarlierRecovery="", LaterRecovery="", Challenge="", Seal="";
    }

    internal interface IAuthority
    {
        // Recheck all owner, connector, job, lease, file and independent head evidence every time.
        // Absent evidence MUST fail. None of these calls may create a new grant or reserve implicitly.
        Measurement Inspect(string nonce);
        void RequireCurrent(string seal, long generation, string expectedIntent);
        // Durable, compare-and-append from explicitly reserved to consumed exactly once.
        // The independent authority also remembers the greatest generation ever issued.
        void ConsumeOnce(string seal, long generation, string intent);
    }
    internal interface ILocal
    {
        // Both archives must keep the original reservation, including through restart.
        void RequireReserved(string seal, long generation, string expectedIntent);
        void RecordOnce(string seal, long generation, string intent);
    }

    private readonly PairedRegistration.ICustody source;
    private readonly IAuthority witness;
    private readonly ILocal local;
    private readonly Task lost;
    private int stage;
    private bool exact;
    internal bool Started { get; private set; }
    private string ticket="", consumed="";
    private long epoch;
    internal Reservation(PairedRegistration.ICustody current, IAuthority external, ILocal installation)
    {
        source=current;
        witness=external;
        local=installation;
        lost=current.Lost;
    }
    public Task Lost => lost;
    static void Require(bool ok) { if(!ok) throw new InvalidOperationException("Reconcile the reservation."); }
    static bool Hex(string value, int chars=64) => value!=null && value.Length==chars &&
        Regex.IsMatch(value,@"\A[a-f0-9]+\z") && value.Trim('0').Length!=0;
    static string Hash(params object[] fields) {
        using var buffer = new MemoryStream();
        using (var stream = new BinaryWriter(buffer,new UTF8Encoding(false,true),true)) {
            foreach (var field in fields) {
                if(field is long n) stream.Write(n);
                else if(field is string s && s.Length<=32768) stream.Write(s);
                else throw new InvalidOperationException();
            }
        }
        using var hash=SHA256.Create();
        return BitConverter.ToString(hash.ComputeHash(buffer.ToArray())).Replace("-","").ToLowerInvariant();
    }

    // This digest never authenticates its own origin. Compare it to an independently
    // issued current grant for the exact observed transaction under the same guard.
    internal static string Commitment(State s, Measurement m)
    {
        Require(m.Generation>0 && m.TrustedIssuer && ExactAccess.Matches(m) && m.Expires>0 &&
                Hex(s.Transaction,32) && s.Exclusive && s.Authenticated && s.TrustedMedia &&
                s.FloorAllowsReturn && s.PriorMetadataVerified && s.OwnerVerified &&
                s.Pending==0 && s.Writers==0 && s.Stopped && s.Continuity &&
                Hex(s.Backup) && s.Backup==s.Readback && s.Data==s.Cold && Hex(s.Cold));
        foreach (var h in new[]{m.Account,m.Identity,m.Signer,m.SecurityFloor,m.Lease,m.Roster,
              m.PreviousRoutes,m.ProposedRoutes,m.Schedule,m.ProfileAndMedia,m.EarlierRecovery,
              s.Offer,s.Binding,s.ManagedSha256}) Require(Hex(h));
        bool back=s.Route=="paired-return";
        Require(back ? Hex(s.Retained) && s.Retained==s.RetainedReadback && s.Retained!=s.Backup &&
                Hex(m.LaterRecovery) && m.EarlierRecovery!=m.LaterRecovery &&
                s.RestoredAndVerified && s.RecoveryConsumed :
                s.Route=="reserved" && !s.RestoredAndVerified && !s.RecoveryConsumed &&
                s.Retained=="" && s.RetainedReadback=="" && m.LaterRecovery=="");
        string domain = "chief.empty-connector.reservation.v1";
        if (m.Connection != null) {
            Require(m.Connection.Transaction==s.Transaction && m.Connection.Phase==(back ? "return" : "forward"));
            domain = "chief.exact-connector.reservation.v2:" + m.Connection.Commitment;
        }
        return Hash(domain,m.Generation,m.Expires,
            m.Account,m.Identity,m.Signer,m.SecurityFloor,m.Lease,m.Roster,m.PreviousRoutes,m.ProposedRoutes,
            m.Schedule,m.ProfileAndMedia,m.EarlierRecovery,m.LaterRecovery,
            s.Transaction,s.Binding,s.Offer,s.Route,s.PriorEngine,s.ManagedEngine,
            s.PriorFile,s.ManagedFile,s.ManagedVersion,s.ManagedSha256,s.ManagedBytes,
            s.Store,s.Cold,s.Backup,s.Retained);
    }

    private void Check(State s, string nonce, string intent, bool initial)
    {
        Require(!lost.IsCompleted && ReferenceEquals(lost, source.Lost) && Hex(nonce));
        var m=witness.Inspect(nonce);
        Require(m.Challenge==nonce && m.Seal==Commitment(s,m) && Hex(m.Seal));
        if(initial) { ticket=m.Seal; epoch=m.Generation; exact=m.Connection!=null; }
        Require(ticket==m.Seal && epoch==m.Generation && exact==(m.Connection!=null));
        local.RequireReserved(ticket,epoch,intent);
        witness.RequireCurrent(ticket,epoch,intent);
        Require(!lost.IsCompleted && m.Expires>DateTime.UtcNow.Ticks);
    }

    public State Read(Phase phase,string challenge)
    {
        int expected=phase switch {
            Phase.Inspect => 0, Phase.ConsumeIntent => 1, Phase.InspectRegistered => 3,
            _ => throw new InvalidOperationException()
        };
        Require(Interlocked.CompareExchange(ref stage,expected+1,expected)==expected);
        var state=source.Read(phase,challenge);
        Require(state.Challenge==challenge && !state.IntentWitnessed);
        Check(state,challenge,consumed,expected==0);
        if(expected==1) {
            // Persist the one-use intent while the installer still owns both locked media.
            // Any failure from here onward is uncertain. Never remove evidence or issue a retry.
            consumed=Hash(exact ? "chief.exact-connector.consume.v2" : "chief.empty-connector.consume.v1",ticket,epoch,challenge);
            Started = true;
            local.RecordOnce(ticket,epoch,consumed);
            witness.ConsumeOnce(ticket,epoch,consumed);
            var fresh=new byte[32];
            using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(fresh);
            Check(state,BitConverter.ToString(fresh).Replace("-","").ToLowerInvariant(),consumed,false);
        }
        // The trusted adapters have now recorded and rechecked this exact intent.
        state.IntentWitnessed = expected != 0;
        return state;
    }

    // A potentially slow final Windows read sits between intent and registration.
    // Do not rely on a historical spend, or a lease-loss callback arriving on time.
    internal void BeforeDispatch(State consumedState)
    {
        Require(Started && Hex(consumed) && Interlocked.CompareExchange(ref stage,3,2)==2);
        var fresh=new byte[32];
        using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(fresh);
        Check(consumedState,BitConverter.ToString(fresh).Replace("-","").ToLowerInvariant(),consumed,false);
    }
}
#endif
