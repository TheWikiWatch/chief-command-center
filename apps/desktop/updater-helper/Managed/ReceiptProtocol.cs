#if CHIEF_PAIR_ONLY
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace ChiefUpdater;

// No issuer, launch path or trust default. The authenticated controller supplies all three calls.
internal static class ReceiptProtocol
{
    internal interface IWitness
    {
        string ExpectedDigest(string transaction,string phase,string challenge);
        byte[] LatestHead(string transaction);
        bool UseChallengeOnce(string transaction,string phase,string challenge,string digest,string headDigest,
            string scope,string observation,long issuedMs,long expiresMs,string connectors);
    }
    internal sealed class Comparison
    {
        internal readonly string Activation="stop", Digest, HeadDigest, Generation, IssuedTicks, ExpiresTicks;
        internal Comparison(string digest,string headDigest,string generation,string issue,string expiry) {
            Digest=digest; HeadDigest=headDigest; Generation=generation; IssuedTicks=issue; ExpiresTicks=expiry;
        }
    }

    const long Epoch=621355968000000000, MaxMs=253402300799999;
    static void Need(bool condition) {
        if(!condition) throw new InvalidOperationException("Receipt held for independent review.");
    }
    internal static bool Hex(string s,int n=64) => s!=null && s.Length==n && s.Trim('0').Length>0 &&
        Regex.IsMatch(s,@"\A[a-f0-9]+\z");
    internal static byte[] Copy(byte[] input) {
        Need(input.Length>0 && input.Length<=65536);
        return (byte[])input.Clone();
    }
    internal static string Sha(byte[] b) {
        using var sha=SHA256.Create();
        return BitConverter.ToString(sha.ComputeHash(b)).Replace("-","").ToLowerInvariant();
    }
    static string Decimal(long n) => n.ToString(CultureInfo.InvariantCulture);
    internal static long Positive(string text,long max=long.MaxValue) {
        Need(text.Length<=19);
        Need(long.TryParse(text,NumberStyles.None,CultureInfo.InvariantCulture,out long n));
        Need(n>0 && n<=max && text==Decimal(n));
        return n;
    }
    internal static Dictionary<string,string> Frame(byte[] raw,string domain,string fields) {
        Need(raw.All(c=>c==10 || (c>=33 && c<=126)));
        string[] lines=Encoding.ASCII.GetString(raw).Split('\n'), keys=fields.Split(' ');
        Need(lines.Length==keys.Length+2 && lines[0]==domain && lines[lines.Length-1]=="");
        var data=new Dictionary<string,string>(StringComparer.Ordinal);
        for(int i=0;i<keys.Length;i++) {
            string line=lines[i+1], prefix=keys[i]+"=";
            Need(line.StartsWith(prefix,StringComparison.Ordinal) && line.Length>prefix.Length &&
                line.IndexOf('=',prefix.Length)<0);
            data.Add(keys[i],line.Substring(prefix.Length));
        }
        return data;
    }
    static Dictionary<string,string> PacketHashes(IDictionary<string,byte[]> packets) {
        var hashes=new Dictionary<string,string>(StringComparer.Ordinal);
        Need(packets.Count==3);
        foreach(var item in packets) {
            Need(item.Key=="launch" || item.Key=="evidence" || item.Key=="owner");
            hashes.Add(item.Key,Sha(Copy(item.Value)));
        }
        Need(hashes.Count==3);
        return hashes;
    }
    internal static string Profiles(Dictionary<string,string> p) {
        string[] list=p["profiles"].Split(',');
        Need(list.Length<=256 && list.Contains(".") && list.Contains("chief") && !list.Contains("default"));
        for(int i=0;i<list.Length;i++) {
            Need((list[i]=="." || Regex.IsMatch(list[i],@"\A[a-z0-9_-]{1,64}\z")) &&
                (i==0 || String.CompareOrdinal(list[i-1],list[i])<0));
        }
        // The roster is restricted to quote-free ASCII atoms by the validation above.
        return "[\""+String.Join("\",\"",list)+"\"]";
    }
    static void Empty(Dictionary<string,string> p) {
        Need(p["permissions"]=="verified-empty" && p["previousConnectors"]=="0" &&
            p["candidateConnectors"]=="0" && p["unresolved"]=="0");
        string roster = Profiles(p);
        Need(p["oauth"]==Sha(Encoding.ASCII.GetBytes(
            "{\"domain\":\"chief.oauth.56.v1\",\"grants\":[],\"profiles\":"+roster+"}")) &&
            p["capabilities"]==Sha(Encoding.ASCII.GetBytes(
            "{\"domain\":\"chief.capabilities.56.v1\",\"profiles\":"+roster+",\"routes\":[]}")));
    }

    internal static Comparison Compare(byte[] receipt, IDictionary<string,byte[]> packets,
        string transaction,string phase,string challenge,string scope,string observation,long nowUnixMs,IWitness witness) =>
        Check(receipt,packets,transaction,phase,challenge,scope,observation,nowUnixMs,witness,null);

    internal static Comparison CompareExact(byte[] receipt, IDictionary<string,byte[]> packets,
        string transaction,string phase,string challenge,string scope,string observation,long nowUnixMs,IWitness witness,
        ExactAccess.IAuthority authority) =>
        Check(receipt,packets,transaction,phase,challenge,scope,observation,nowUnixMs,witness,authority ?? throw new ArgumentNullException(nameof(authority)));

    static Comparison Check(byte[] receipt, IDictionary<string,byte[]> packets,
        string transaction,string phase,string challenge,string scope,string observation,long nowUnixMs,IWitness witness,
        ExactAccess.IAuthority? authority)
    {
        Need(Hex(transaction,32) && (phase=="prepared" || phase=="healthy") &&
            Hex(challenge) && Hex(scope) && Hex(observation) && nowUnixMs>0 && nowUnixMs<=MaxMs);
        byte[] raw=Copy(receipt);
        var hashes=PacketHashes(packets);
        string expected=witness.ExpectedDigest(transaction,phase,challenge);
        Need(Hex(expected));
        byte[] latest=Copy(witness.LatestHead(transaction));
        string digest=Sha(raw), headDigest=Sha(latest);
        Need(digest==expected);
        var h=Frame(latest,"chief.receipt.head.v1","transaction generation phase seal reservation intent spend");
        bool exact=authority!=null;
        var p=Frame(raw,exact ? "chief.receipt.first-start.v2" : "chief.receipt.first-start.v1",
            "transaction phase challenge scope observation issuedMs expiresMs issuedTicks expiresTicks generation head profiles "+
            "inventory previous candidate permissions previousConnectors candidateConnectors unresolved oauth capabilities "+
            (exact ? "account installation continuity " : "")+"launch evidence owner");
        Need(h["transaction"]==transaction && h["phase"]=="spent" && h["generation"]==p["generation"]);
        foreach(string value in new[]{h["seal"],h["reservation"],h["intent"],h["spend"],
            p["inventory"],p["previous"],p["candidate"]}) Need(Hex(value));
        Positive(p["generation"]);
        Need(p["transaction"]==transaction && p["phase"]==phase && p["challenge"]==challenge &&
            p["scope"]==scope && p["observation"]==observation && p["head"]==headDigest);
        long start=Positive(p["issuedMs"],MaxMs), end=Positive(p["expiresMs"],MaxMs);
        Need(start<=nowUnixMs && nowUnixMs<end &&
            p["issuedTicks"]==Decimal(checked(Epoch+start*10000)) &&
            p["expiresTicks"]==Decimal(checked(Epoch+end*10000)));
        if (authority == null) Empty(p);
        else ExactAccess.Read(authority,transaction,phase,challenge,nowUnixMs).RequireReceipt(p);
        Need(p["launch"]==hashes["launch"] && p["evidence"]==hashes["evidence"] && p["owner"]==hashes["owner"]);
        // This is a nonce check only. It neither creates nor consumes a registration grant.
        Need(witness.UseChallengeOnce(transaction,phase,challenge,digest,headDigest,scope,observation,
            start,end,exact ? p["inventory"] : ""));
        return new Comparison(digest,headDigest,p["generation"],p["issuedTicks"],p["expiresTicks"]);
    }
}
#endif
