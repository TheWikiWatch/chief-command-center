#if CHIEF_PAIR_ONLY
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace ChiefUpdater;

// Internal to a future signed controller. No job, CLI, JSON or environment entry.
// Nothing returned here is a successful launch, permission to start or a rollback command.
internal sealed class PairedRegistration
{
    internal enum Result { Blocked, Unresolved, RegisteredNeedsReconciliation }
    internal enum Phase { Inspect, ConsumeIntent, InspectRegistered }

    // Supplied only by the controller while holding its independent writer lease.
    // At ConsumeIntent, atomically take the exact reservation and durably witness
    // the registration intent BEFORE replying. Refuse another take, including after
    // a lost reply. Never release the lease or retry on an unresolved operation.
    internal interface ICustody
    {
        Task Lost { get; }
        Observation Read(Phase phase, string challenge);
    }

    // Deliberately no default-positive observations. The authenticated binding must
    // commit to the actual account, publisher, both signed packages and their paths,
    // transaction, floor, lease, owner, ACLs, OAuth and exact effective capability
    // evidence, cold backup, data, settings, schedules, and retained work on return.
    internal sealed class Observation
    {
        internal string Challenge = "", Transaction = "", Binding = "", Route = "";
        internal string PriorEngine = "", ManagedEngine = "", Offer = "";
        internal string PriorFile = "", ManagedFile = "", ManagedVersion = "", ManagedSha256 = "";
        internal string Store = "", InstalledSha256 = "", Data = "", Cold = "", Backup = "", Readback = "";
        internal string Retained = "", RetainedReadback = "";
        internal long ManagedBytes = -1;
        internal int Writers = -1, Pending = -1;
        internal bool Authenticated = false, Exclusive = false, TrustedMedia = false, OwnerVerified = false, FloorAllowsReturn = false;
        internal bool IntentWitnessed = false, Stopped = false, Continuity = false, PriorMetadataVerified = false;
        internal bool RestoredAndVerified = false, RecoveryConsumed = false;
    }

    const string Name = "ChiefCommandCenter";
    const string Publisher = "r5zc1yrh12rm4";
    const string Previous = "0.1.56";
    const string PreviousEngine = "53d13abe4a546fb5619e07034a761e55508dab7c";
    const string ManagedEngine = "a6bc8bfa0e5f0423ee5244c39e2aa9b426e0a3bd";
    const string PriorPin = "983ab6f954d6354122dc4c5b516e5e2fceedeb375131278ecc5061c1db053945";
    const long PriorBytes = 805707889;
    int used;

    static bool Digest(string s, int length = 64) =>
        s != null && s.Length == length && Regex.IsMatch(s, @"\A[0-9a-f]+\z") && s.Trim('0').Length != 0;
    static void Require(bool value)
    {
        if (!value) throw new InvalidOperationException("Paired registration held.");
    }

    static bool CanonicalVersion(string value) =>
        Version.TryParse(value, out var v) && v.ToString() == value && v.Revision == -1 &&
        v.Major <= 65535 && v.Minor <= 65535 && v.Build is >= 0 and <= 65535 &&
        v > new Version(Previous);

    static void Media(string file, string version, long bytes)
    {
        Require(Regex.IsMatch(file, @"\A[A-Za-z]:\\") && Path.GetFullPath(file) == file &&
            file.IndexOf(':', 2) == -1 && file.IndexOfAny(new[] { '#', '?', '%' }) == -1 &&
            Path.GetFileName(file) == $"{Name}-{version}.msix" &&
            new DriveInfo(file.Substring(0, 3)).DriveType == DriveType.Fixed &&
            bytes > 0 && new FileInfo(file).Length == bytes);
        for (string? path = file; path != null; path = Path.GetDirectoryName(path))
            Require((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0);
    }

    static Observation Read(ICustody owner, Task lost, Phase phase)
    {
        Require(!lost.IsCompleted);
        byte[] bytes = new byte[32];
        using (var random = RandomNumberGenerator.Create()) random.GetBytes(bytes);
        string challenge = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        var s = owner.Read(phase, challenge);
        Require(!lost.IsCompleted && s.Challenge == challenge && Digest(challenge) &&
            s.PriorEngine == PreviousEngine && s.ManagedEngine == ManagedEngine && Digest(s.Offer) &&
            Digest(s.Transaction, 32) && Digest(s.Binding) && Digest(s.ManagedSha256) &&
            s.ManagedSha256 != PriorPin && CanonicalVersion(s.ManagedVersion) &&
            s.Authenticated && s.Exclusive && s.TrustedMedia && s.OwnerVerified && s.FloorAllowsReturn &&
            s.Stopped && s.Continuity && s.PriorMetadataVerified && s.Pending == 0 && s.Writers == 0 &&
            s.IntentWitnessed == (phase != Phase.Inspect) &&
            Digest(s.Cold) && s.Data == s.Cold && Digest(s.Backup) && s.Readback == s.Backup);
        bool restore = s.Route == "paired-return";
        Require(restore
            ? s.RestoredAndVerified && s.RecoveryConsumed && Digest(s.Retained) && s.RetainedReadback == s.Retained
            : s.Route == "reserved" && !s.RestoredAndVerified && !s.RecoveryConsumed &&
              s.Retained == "" && s.RetainedReadback == "");
        bool expectPrior = phase == Phase.InspectRegistered ? restore : !restore;
        Require(s.InstalledSha256 == (expectPrior ? PriorPin : s.ManagedSha256));
        return s;
    }

    // Keep a value snapshot. A reused mutable observation cannot rewrite an earlier check.
    static (string tx, string binding, string offer, string route, string prior, string file, string version,
            string hash, long bytes, string store, string cold, string backup, string retained) Bound(Observation s) =>
        (s.Transaction, s.Binding, s.Offer, s.Route, s.PriorFile, s.ManagedFile, s.ManagedVersion,
         s.ManagedSha256, s.ManagedBytes, s.Store, s.Cold, s.Backup, s.Retained);

    static InstalledPackage Inspect(WindowsDeployment deployment, string version, string store)
    {
        var p = deployment.FindInstalled(Name) ?? throw new InvalidOperationException();
        Require(p.Name == Name && p.FamilyName == Name + "_" + Publisher && p.PublisherId == Publisher &&
            p.Architecture == "x64" && p.Version == version + ".0" &&
            p.Volume != null && !p.Volume.IsOffline && Regex.IsMatch(store, @"\A[A-Za-z]:\\") &&
            Path.GetFullPath(store) == store &&
            string.Equals(p.Volume.PackageStorePath.TrimEnd('\\'), store, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(p.Location, Path.Combine(store, p.FullNameFor(p.Version)), StringComparison.OrdinalIgnoreCase));
        return p;
    }

    // Retain both read locks through completion. A lost lease or timeout never
    // publishes a late result and never calls an activation or retry fallback.
    static async Task Settle(Task operation, IDisposable first, IDisposable second)
    {
        using (first)
        using (second)
        {
            try { await operation.ConfigureAwait(false); }
            catch { /* Outcome is already unresolved. Independent recovery must inspect it. */ }
        }
    }

    internal Task Pending { get; private set; } = Task.CompletedTask;

    internal async Task<Result> RegisterAsync(Reservation owner, Action alive)
    {
        if (Interlocked.Exchange(ref used, 1) != 0) return Result.Blocked;
        LockedPackage? prior = null, next = null;
        try
        {
            var lost = owner.Lost;
            var plan = Bound(Read(owner, lost, Phase.Inspect));
            bool restore = plan.route == "paired-return";
            string from = restore ? plan.version : Previous;
            string to = restore ? Previous : plan.version;
            var deployment = new WindowsDeployment();
            Inspect(deployment, from, plan.store);
            Media(plan.prior, Previous, PriorBytes);
            Media(plan.file, plan.version, plan.bytes);
            prior = LockedPackage.Open(plan.prior, PriorPin, false);
            next = LockedPackage.Open(plan.file, plan.hash, false);
            var consumed = Read(owner, lost, Phase.ConsumeIntent);
            Require(Bound(consumed) == plan);
            var current = Inspect(deployment, from, plan.store);
            owner.BeforeDispatch(consumed);
            Require(!lost.IsCompleted && Bound(consumed) == plan);
            alive();
            Task add = deployment.AddClosedAsync(restore ? plan.prior : plan.file, current, restore);
            if (await Task.WhenAny(add, lost, deployment.ClosedUncertain, Task.Delay(TimeSpan.FromMinutes(20))).ConfigureAwait(false) != add ||
                deployment.ClosedUncertain.IsCompleted || lost.IsCompleted)
            {
                Pending = Settle(add, prior, next);
                prior = next = null;
                return Result.Unresolved;
            }
            await add.ConfigureAwait(false);
            alive();
            Inspect(deployment, to, plan.store);
            Require(Bound(Read(owner, lost, Phase.InspectRegistered)) == plan);
            return Result.RegisteredNeedsReconciliation;
        }
        catch { return owner.Started ? Result.Unresolved : Result.Blocked; }
        finally
        {
            next?.Dispose();
            prior?.Dispose();
        }
    }
}
#endif
