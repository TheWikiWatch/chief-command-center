#if CHIEF_PAIR_ONLY
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Measurement = ChiefUpdater.Reservation.Measurement;

namespace ChiefUpdater;

// A single existing connection, measured without discovery. Never infer approval from
// an enabled flag, a login, a tool listing or a proposal to create a new connection.
internal sealed class ExactAccess
{
    // Supplied only by the controller under its existing continuous lease. The authority
    // must verify the retained grant and current revocation state independently before
    // rechecking BOTH effective inventories against it for this nonce. A host may never
    // implement this by hashing the request, a settings file or the presented claim.
    internal interface IAuthority
    {
        string ExpectedClaim(string transaction, string phase, string nonce);
        byte[] ObservedClaim(string transaction, string phase, string nonce);
    }

    const string Fields = "transaction phase owner installation scope observation profiles issuedMs expiresMs " +
        "permissions previousConnectors candidateConnectors unresolved historical previous candidate oauth capabilities inventory";
    const long Epoch = 621355968000000000;
    const long Maximum = 253402300799999;
    internal readonly string Transaction, Phase, Inventory, Commitment;
    readonly string owner, installation, previous, candidate, roster;
    readonly long issued, expires;
    readonly Dictionary<string,string> fields;

    static void Need(bool ok)
    {
        if (!ok) throw new InvalidOperationException("Independent connection evidence required.");
    }

    static string Hash(string value) => ReceiptProtocol.Sha(Encoding.ASCII.GetBytes(value));

    // Only lowercase digest strings and strictly verified ASCII roster atoms are allowed
    // here. The key order and delimiters match the inventory producer exactly.
    static string InventoryDigest(Dictionary<string,string> p, string names)
    {
        const string keys = "candidate capabilities domain historical installation oauth owner previous profiles scope";
        var items = keys.Split(' ').Select(key => {
            var value = key == "domain" ? "chief.connector.inventory.v2" : p[key];
            return "\"" + key + "\":" + (key == "profiles" ? names : "\"" + value + "\"");
        });
        return Hash("{" + String.Join(",", items) + "}");
    }

    private ExactAccess(byte[] raw, string transaction, string phase, string expected, long now)
    {
        Need(ReceiptProtocol.Hex(expected) && ReceiptProtocol.Sha(raw) == expected);
        var p = ReceiptProtocol.Frame(raw, "chief.connector.exact.v2", Fields);
        Need(p["transaction"] == transaction && ReceiptProtocol.Hex(transaction,32) && p["phase"] == phase &&
            (phase == "forward" || phase == "return" || phase == "prepared" || phase == "healthy"));
        Need(p["permissions"] == "verified-exact" && p["previousConnectors"] == "1" &&
            p["candidateConnectors"] == "1" && p["unresolved"] == "0");
        foreach (var key in new[] { "owner", "installation", "scope", "observation" })
            Need(ReceiptProtocol.Hex(p[key]));
        Need(new[] { p["owner"], p["installation"], p["scope"], p["observation"] }.Distinct(StringComparer.Ordinal).Count() == 4);
        var roles = new HashSet<string>(StringComparer.Ordinal);
        foreach (var key in new[] { "historical", "previous", "candidate", "oauth", "capabilities", "inventory" })
            Need(ReceiptProtocol.Hex(p[key]) && roles.Add(p[key]));
        string names = ReceiptProtocol.Profiles(p);
        foreach (var name in p["profiles"].Split(','))
            Need(name == "." || ((name[0] != '-' && name[0] != '_') && !name.Contains("__")));
        Need(p["oauth"] != Hash("{\"domain\":\"chief.oauth.56.v1\",\"grants\":[],\"profiles\":" + names + "}") &&
            p["capabilities"] != Hash("{\"domain\":\"chief.capabilities.56.v1\",\"profiles\":" + names + ",\"routes\":[]}"));
        Need(InventoryDigest(p,names) == p["inventory"]);
        issued = ReceiptProtocol.Positive(p["issuedMs"],Maximum);
        expires = ReceiptProtocol.Positive(p["expiresMs"],Maximum);
        Need(now >= issued && now < expires);
        Transaction = transaction;
        Phase = phase;
        Commitment = expected;
        Inventory = p["inventory"];
        owner = p["owner"];
        installation = p["installation"];
        previous = p["previous"];
        candidate = p["candidate"];
        roster = Hash(names);
        fields = p;
    }

    internal static ExactAccess Read(IAuthority authority, string transaction, string phase, string nonce, long now)
    {
        Need(ReceiptProtocol.Hex(nonce));
        string expected = authority.ExpectedClaim(transaction, phase, nonce);
        byte[] raw = ReceiptProtocol.Copy(authority.ObservedClaim(transaction, phase, nonce));
        return new ExactAccess(raw, transaction, phase, expected, now);
    }

    // A claim can never turn an empty observation into a configured one, or vice versa.
    // The digest is stable for the phase. Authorization is freshly challenged on every read.
    internal static bool Matches(Measurement m)
    {
        var claim = m.Connection;
        if (claim == null) return m.EmptyOnBoth && m.AccessScope == "" && m.AccessObservation == "";
        return !m.EmptyOnBoth && claim.owner == m.Account && claim.installation == m.Identity &&
            claim.fields["scope"] == m.AccessScope && claim.fields["observation"] == m.AccessObservation &&
            claim.previous == m.PreviousRoutes && claim.candidate == m.ProposedRoutes &&
            claim.roster == m.Roster && m.Expires <= checked(Epoch + claim.expires * 10000L) &&
            m.Expires > checked(Epoch + claim.issued * 10000L);
    }

    internal void RequireReceipt(Dictionary<string,string> p)
    {
        foreach (var key in new[] { "transaction", "phase", "scope", "observation", "issuedMs", "expiresMs",
            "profiles", "inventory", "permissions", "previousConnectors", "candidateConnectors", "unresolved",
            "oauth", "capabilities" })
            Need(p[key] == fields[key]);
        // The receipt's previous and candidate identify cold data and package, not tool
        // inventories. Their digests are bound to the independently measured observation.
        Need(p["account"] == owner && p["installation"] == installation && p["continuity"] == Commitment);
    }
}
#endif
