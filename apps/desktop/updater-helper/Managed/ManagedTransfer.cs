#if CHIEF_PAIR_ONLY
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Phase = ChiefUpdater.PairedRegistration.Phase;
using Observation = ChiefUpdater.PairedRegistration.Observation;
using Result = ChiefUpdater.PairedRegistration.Result;

namespace ChiefUpdater;

// There is deliberately no provider in the ordinary updater. Only a trusted, in-process
// observer may establish a window. Never construct an authority from desktop or job input.
internal static partial class ManagedTransfer
{
    internal sealed class Scope
    {
        internal readonly string Root, ReceiptRoot, Records, Layout, Transaction, Inventory, OriginalData, LaterData, Connectors;
        internal readonly string[] Members;
        internal readonly bool Return;

        internal Scope(string root, string receipts, string records, string layout,
            string transaction, string inventory, string[] members, bool returning, string baseline, string later, string connectors = "")
        {
            Need((layout == "standard" || layout == "adopted") && Hex(transaction, 32) &&
                 Hex(inventory) && members.Length > 0 && Hex(baseline) &&
                 (returning ? Hex(later) && later != baseline : later == ""));
            // Release receipts never belong to the tree being restored or the data store.
            static bool Separate(string a, string b)
            {
                a = Path.GetFullPath(a).TrimEnd('\\') + "\\";
                b = Path.GetFullPath(b).TrimEnd('\\') + "\\";
                return !a.StartsWith(b, StringComparison.OrdinalIgnoreCase) &&
                       !b.StartsWith(a, StringComparison.OrdinalIgnoreCase);
            }
            Need(Separate(root, receipts) && Separate(root, records) && Separate(receipts, records));
            Need(connectors == "" || Hex(connectors));
            Connectors = connectors;
            OriginalData = baseline;
            LaterData = later;
            Root = root;
            ReceiptRoot = receipts;
            Records = records;
            Layout = layout;
            Transaction = transaction;
            Inventory = inventory;
            Members = (string[])members.Clone();
            Return = returning;
        }
    }

    internal interface IHost
    {
        Task Lost { get; }
        AuthorityStore.IWitness Witness { get; }
        // All calls run under the same externally retained account, job and writer lease.
        // Verify both media signatures, floor, observed registration and complete permissions.
        Observation Read(Phase phase, string challenge);
        Reservation.Measurement Measure(string challenge);
        // Record an irreversible intent BEFORE handing off to the OS. A missing or conflicting
        // acknowledgment is always unresolved, even after a cold restart.
        void Record(string commitment);
        bool Recorded(string commitment);
        // Must come from an independent reconciliation against the actual installed package,
        // earlier data, current stopped owner, consumed return grant and retained newer work.
        string ReturnAuthorization(string challenge);
    }

    internal sealed class Prior
    {
        internal readonly Scope Window;
        internal readonly IHost Owner;
        internal Prior(Scope window, IHost owner) { Window = window; Owner = owner; }
    }

    internal enum Recovery { Hold, InspectRegistration }
    internal sealed class Check
    {
        internal readonly Recovery Status;
        internal readonly string Proof;
        internal Check(Recovery status, string proof) { Status = status; Proof = proof; }
    }

    static void Need(bool value)
    {
        if (!value) throw new InvalidOperationException("The managed transfer must be reconciled.");
    }
    static bool Hex(string value, int n = 64) =>
        value != null && value.Length == n && Regex.IsMatch(value, @"\A[a-f0-9]+\z") && value.Trim('0').Length > 0;

    static string Challenge()
    {
        var b = new byte[32];
        using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(b);
        return BitConverter.ToString(b).Replace("-", "").ToLowerInvariant();
    }

    internal static string Fingerprint(params string[] fields)
    {
        using var buffer = new MemoryStream();
        using (var binary = new BinaryWriter(buffer, new UTF8Encoding(false, true), true))
        {
            foreach (var f in fields) { Need(f != null && f.Length <= 32768); binary.Write(f!); }
        }
        using var sha = SHA256.Create();
        return BitConverter.ToString(sha.ComputeHash(buffer.ToArray())).Replace("-", "").ToLowerInvariant();
    }

    static string Spent(Scope scope, AuthorityStore.Snapshot snapshot, string receipt)
    {
        Need(snapshot.Status == "spent" && snapshot.Generation > 0 &&
             Hex(snapshot.Seal) && Hex(snapshot.Intent) && Hex(receipt));
        string origin = scope.Connectors == "" ? "chief.registration.spent.v1" :
            "chief.registration.spent.exact.v2:" + scope.Connectors;
        return Fingerprint(origin, scope.Transaction, scope.Layout, scope.Inventory,
            scope.OriginalData, scope.LaterData, scope.Return ? "paired-return" : "reserved", snapshot.Generation.ToString(
                System.Globalization.CultureInfo.InvariantCulture), snapshot.Seal, snapshot.Intent, receipt);
    }

    // A spent intent never proves that Windows received, finished or cancelled a request.
    // A replacement process may inspect registration, but cannot obtain a dispatch ticket here.
    internal static Check InspectStopped(Scope scope, IHost host)
    {
        try
        {
            Need(!host.Lost.IsCompleted);
            using var store = new AuthorityStore(scope.Records, host.Witness, host.Measure);
            string receipt = Observe103.InspectStopped(scope.Root, scope.Layout, scope.Transaction,
                scope.Members, scope.Inventory, scope.ReceiptRoot);
            string proof = Spent(scope, store.InspectOnly(), receipt);
            Need(host.Recorded(proof) && !host.Lost.IsCompleted &&
                 Spent(scope, store.InspectOnly(), receipt) == proof);
            return new Check(Recovery.InspectRegistration, proof);
        }
        catch { return new Check(Recovery.Hold, ""); }
    }

    // Different direction, different storage, fresh authority. Every input belongs to exactly
    // one transaction. This digest is a comparison, never its own authorization.
    internal static string ReturnBinding(Scope scope, Observation s, string spent) =>
        Fingerprint("chief.registration.recovery.v1", spent, scope.Transaction, scope.Layout,
            scope.Inventory, scope.OriginalData, scope.LaterData, s.Binding, s.Offer, s.Cold, s.Backup, s.Retained, s.ManagedSha256,
            s.PriorEngine, s.ManagedEngine, s.ManagedVersion, s.Store);

    private sealed class Session : PairedRegistration.ICustody, Reservation.ILocal, IDisposable
    {
        readonly Scope plan;
        readonly IHost host;
        readonly Prior? prior;
        readonly Observe103 files;
        readonly AuthorityStore store;
        readonly Task lost;
        readonly Task ownerLost;
        readonly Task? priorLost;
        internal Session(Scope scope, IHost owner, Prior? previous)
        {
            plan = scope;
            host = owner;
            prior = previous;
            Need(plan.Return == (prior != null));
            ownerLost = host.Lost;
            priorLost = previous?.Owner.Lost;
            Need(!ownerLost.IsCompleted && priorLost?.IsCompleted != true);
            files = Observe103.Acquire(plan.Root, plan.Layout, plan.Transaction,
                plan.Members, plan.Inventory, plan.ReceiptRoot);
            try
            {
                lost = priorLost == null ? Task.WhenAny(ownerLost, files.Lost) :
                    Task.WhenAny(ownerLost, files.Lost, priorLost);
                store = new AuthorityStore(scope.Records, owner.Witness, Measure);
            }
            catch { files.Dispose(); throw; }
        }
        public Task Lost => lost;
        void Stable()
        {
            Need(!lost.IsCompleted && ReferenceEquals(host.Lost, ownerLost) && !ownerLost.IsCompleted &&
                 !files.Lost.IsCompleted && files.Recheck() == plan.Inventory);
            Alive();
        }
        void Alive()
        {
            Need(!ownerLost.IsCompleted && !files.Lost.IsCompleted && ReferenceEquals(host.Lost, ownerLost) &&
                 (prior == null || (priorLost != null && ReferenceEquals(prior.Owner.Lost, priorLost) && !priorLost.IsCompleted)));
        }
        Reservation.Measurement Measure(string nonce)
        {
            Stable();
            var m = host.Measure(nonce);
            Need(m.Challenge == nonce && m.TrustedIssuer && m.Connection == null);
            if (plan.Connectors == "") Need(m.EmptyOnBoth && !(host is ExactAccess.IAuthority));
            else
            {
                Need(!m.EmptyOnBoth && host is ExactAccess.IAuthority);
                m.Connection = ExactAccess.Read((ExactAccess.IAuthority)host, plan.Transaction,
                    plan.Return ? "return" : "forward", nonce, DateTimeOffset.UtcNow.ToUnixTimeMilliseconds());
                Need(m.Connection.Inventory == plan.Connectors && ExactAccess.Matches(m));
            }
            Stable();
            return m;
        }
        public Observation Read(Phase phase, string nonce)
        {
            Stable();
            var s = host.Read(phase, nonce);
            Need(Hex(nonce) && s.Challenge == nonce && s.Transaction == plan.Transaction && Hex(s.Binding) &&
                 s.Route == (plan.Return ? "paired-return" : "reserved") && s.Stopped &&
                 s.Writers == 0 && s.Pending == 0 && s.Continuity && s.Exclusive && s.OwnerVerified &&
                 s.Authenticated && s.TrustedMedia && s.PriorMetadataVerified && s.FloorAllowsReturn &&
                 Hex(s.Cold) && s.Cold == s.Data && Hex(s.Backup) && s.Backup == s.Readback);
            var observed = Measure(Challenge());
            Need(!s.IntentWitnessed && plan.OriginalData == Fingerprint("chief.cold.v1", s.Cold,
                s.Backup, observed.EarlierRecovery, observed.Roster, observed.Schedule,
                observed.ProfileAndMedia, observed.Account, observed.Identity, observed.Signer));
            if (plan.Return)
                Need(plan.LaterData == Fingerprint("chief.retained.v1", s.Retained, observed.LaterRecovery));
            string previous = "";
            if (prior != null)
            {
                var p = prior.Window;
                Need(!p.Return && p.Connectors == plan.Connectors && p.OriginalData == plan.OriginalData && p.Transaction == plan.Transaction && p.Layout == plan.Layout &&
                     p.Root == plan.Root && !String.Equals(p.Records, plan.Records, StringComparison.OrdinalIgnoreCase) &&
                     !String.Equals(p.ReceiptRoot, plan.ReceiptRoot, StringComparison.OrdinalIgnoreCase) &&
                     s.RestoredAndVerified && s.RecoveryConsumed && Hex(s.Retained) &&
                     s.Retained != s.Backup && s.RetainedReadback == s.Retained);
                string retained = files.InspectEarlier(p.Members, p.Inventory, p.ReceiptRoot);
                var stopped = AuthorityStore.InspectOnly(p.Records, prior.Owner.Witness);
                string priorProof = Spent(p, stopped, retained);
                Need(prior.Owner.Recorded(priorProof) && !prior.Owner.Lost.IsCompleted);
                previous = ReturnBinding(plan, s, priorProof);
                Need(host.ReturnAuthorization(nonce) == previous);
            }
            s.Binding = Fingerprint("chief.registration.window.v1", s.Binding, plan.Inventory,
                plan.Transaction, plan.Layout, plan.Root, plan.ReceiptRoot, plan.Records,
                plan.OriginalData, plan.LaterData, previous);
            if (observed.Connection != null)
                s.Binding = Fingerprint("chief.registration.exact.v2", s.Binding, plan.Connectors, observed.Connection.Commitment);
            Stable();
            return s;
        }
        public void RequireReserved(string seal, long generation, string intent)
        {
            Stable();
            store.RequireReserved(seal, generation, intent);
            if (intent != "")
            {
                var proof = Spent(plan, store.InspectOnly(), files.Receipt);
                Need(host.Recorded(proof));
            }
        }
        public void RecordOnce(string seal, long generation, string intent)
        {
            Stable();
            files.Consume();
            Stable();
            store.RecordOnce(seal, generation, intent);
        }

        private sealed class Witness : Reservation.IAuthority
        {
            readonly Session owner;
            internal Witness(Session owner) { this.owner = owner; }
            public Reservation.Measurement Inspect(string nonce) => owner.store.Inspect(nonce);
            public void RequireCurrent(string seal, long generation, string intent) =>
                owner.store.RequireCurrent(seal, generation, intent);
            public void ConsumeOnce(string seal, long generation, string intent)
            {
                owner.Stable();
                owner.store.ConsumeOnce(seal, generation, intent);
                owner.Stable();
                string record = Spent(owner.plan, owner.store.InspectOnly(), owner.files.Receipt);
                owner.host.Record(record);
                Need(owner.host.Recorded(record));
                owner.Stable();
            }
        }

        internal string Reserve()
        {
            var nonce = Challenge();
            string seal = store.Issue(Read(Phase.Inspect, nonce), nonce);
            Stable();
            return seal;
        }
        internal async Task<Result> Dispatch(Action unresolved)
        {
            var gate = new PairedRegistration();
            var decision = await gate.RegisterAsync(new Reservation(this, new Witness(this), this), Alive)
                .ConfigureAwait(false);
            // A timed-out OS request may still own the media. Never drop the file or
            // writer handles in the surviving process while a request can still finish.
            try { if (!gate.Pending.IsCompleted) unresolved(); }
            finally { await gate.Pending.ConfigureAwait(false); }
            return decision;
        }
        public void Dispose() { try { store.Dispose(); } finally { files.Dispose(); } }
    }

    // Only an authenticated in-process integration may supply an operation. No provider is
    // linked in the daily updater, diagnostic package or release configuration.
    internal enum Operation { None, Reserve, Apply, Inspect }
    internal interface IInvocation : IDisposable
    {
        Operation Request { get; }
        IHost Host { get; }
        Scope Window { get; }
        Prior? Original { get; }
        void Report(string disposition, string receipt);
    }
    static partial void OpenAuthorized(ref IInvocation? operation);

    internal static int Run()
    {
        IInvocation? request = null;
        bool attempting = false;
        try
        {
            OpenAuthorized(ref request);
            if (request == null) return 3;
            using (request)
            {
                var scope = request.Window;
                var owner = request.Host;
                switch (request.Request)
                {
                    case Operation.Reserve:
                        request.Report("reserved", Reserve(scope, owner, request.Original));
                        return 0;
                    case Operation.Apply:
                        attempting = true;
                        bool reported = false;
                        var result = Apply(scope, owner, request.Original, () =>
                        {
                            reported = true;
                            request.Report(Result.Unresolved.ToString(), "");
                        }).GetAwaiter().GetResult();
                        if (!reported) request.Report(result.ToString(), "");
                        // Never advertise a completed installation, even after a matched recheck.
                        return result == Result.Blocked ? 3 : 4;
                    case Operation.Inspect:
                        var status = InspectStopped(scope, owner);
                        request.Report(status.Status.ToString(), status.Proof);
                        return status.Status == Recovery.Hold ? 3 : 4;
                    default: return 3;
                }
            }
        }
        catch { return attempting ? 4 : 3; }
    }

    // Keep issuance separate. Missing data at startup or after a restart never calls Issue.
    internal static string Reserve(Scope plan, IHost owner, Prior? previous = null)
    {
        using var scope = new Session(plan, owner, previous);
        return scope.Reserve();
    }

    static async Task<Result> Apply(Scope plan, IHost owner, Prior? previous, Action unresolved)
    {
        bool entered = false;
        try
        {
            using var scope = new Session(plan, owner, previous);
            entered = true;
            return await scope.Dispatch(unresolved).ConfigureAwait(false);
        }
        catch { return entered ? Result.Unresolved : Result.Blocked; }
    }
}
#endif
