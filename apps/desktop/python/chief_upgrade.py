from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat


HERE = Path(__file__).resolve().parent
PIN = "436fc52121d9d5c4aaa950bbd2256e01f3b3cbc0b33362dcaee0438c4a81dd96"
PATCHED = "53d13abe4a546fb5619e07034a761e55508dab7c"
UPSTREAM = "3b421578588243f920886e6fe79a6faa87ea026e"
BRIDGE = Path("plugins/chief-dashboard-bridge")
LEDGER = "ledger/learning_ledger.py"
SCRIPT = Path("scripts/learning_ledger.py")
WORK = ".chief-bridge-update"
STAMP = {
    "distribution": "chief-command-center", "updateMechanism": "external",
    "baseVersion": "0.23.1", "displayVersion": "0.23.1+chief",
    "commit": PATCHED, "upstreamCommit": UPSTREAM,
}


class Blocked(Exception):
    """Only constant reason codes may leave the provision boundary."""


def require(ok, code):
    if not ok:
        raise Blocked(code)


@dataclass(frozen=True)
class Handoff:
    """Required profile, package and shutdown state for this supported upgrade."""
    packaged_version: str
    last_version: str
    healthy_version: str
    last_hermes: str
    provision_key: str
    schema: int
    own_ledger: bool
    installation_verified: bool
    profile_verified: bool
    exclusive_shutdown: bool
    backup_verified: bool
    restore_pending: bool
    ports_unchanged: bool

    def check(self, stamp):
        require(self.packaged_version == "0.1.56" and self.last_version in ("0.1.54", "0.1.55", "0.1.56")
                and self.healthy_version == self.last_version, "unhealthy-or-unknown-installation")
        require(type(self.schema) is int and self.schema == 1 and self.last_hermes == PATCHED
                and isinstance(stamp, dict) and all(stamp.get(k) == v for k, v in STAMP.items()), "runtime-mismatch")
        require(isinstance(self.provision_key, str)
                and re.fullmatch(re.escape(self.last_version) + r":[0-9a-f]{1,8}", self.provision_key), "unknown-setup")
        require(self.own_ledger is False and self.restore_pending is False and all(x is True for x in (
            self.installation_verified, self.profile_verified, self.exclusive_shutdown,
            self.backup_verified, self.ports_unchanged)), "unsafe-handoff")


def pins():
    old = {'README.md': [9253, '1004da3b6c2966660128a0f56b360ef5507b1ceb07d64a585f6db5fab824f3eb'], '__init__.py': [11632, '0edfc7d2a0e682362ca82e81f4a9430c0448146affd0665abd1a75be94388591'], 'adapter.py': [23330, 'cfda5b24a34cf93277ceb6717cdbd7e971d69a2134277543588e914f9b4fd380'], 'app_look.py': [6696, 'a5be73475685cf28a6c357a4893a4279706e192a71aba6a7e7d2ffcc0e8d0ee2'], 'bridge_token.py': [2222, 'ea6832589f27254f7022a2e53e43f2bfa9d000f03d0cf081bcdd725e27768b76'], 'changes.py': [4867, 'd03a452496d8685e4cb077192288185f4a9eea7511ad1a41bca09d01da095be5'], 'chat_state.py': [46852, 'ae6e234014545316cb47e37cb226df59e6bb7b99c944e02866c3561cf7b5776c'], 'connections.py': [48394, '69c518e40f968331982be49b547f63a7e296784b6e8012cff3eeec527956fe49'], 'data.py': [78927, 'bf9b21fbb8fc4c06ea8cfd490944f2d301843392acf93c966a8cc71140b9d330'], 'delivery.py': [2870, 'f6bc0078b754fbce22e715b89f086f1256828a2a421646786d7830669ca6b1e7'], 'fleet.py': [27783, 'd0c8454c3bca0bfc813f592c510fd8c2cd88f0a30106fc66207528fbe2244269'], 'google_local.py': [15595, '84209296737386cca193a4bef1a45632da76e0a71e5efa0f2c77baf946f15439'], 'hermes_api.py': [19544, 'cb4d0f74082390f59880defb68adade3718092e3b8d732b7b06f6fbf4d53a2b9'], 'identity.py': [2251, '1da08e30cba23c5bb551de6cee12e2c3a89bd83004899f4690189ff627d27c9f'], 'learning.py': [9396, 'f3dd808e73f4ee6237dc62f39a0ab431dba5f7a51d29a7743f24c975cb2ec823'], 'ledger/learning_ledger.py': [63682, 'bcdc30870657e38c820e39fe35059fc6baa624a4ed3ddf120122076cdab59e16'], 'local_ai.py': [18038, 'ddd7d197a6c9a4e7832bd38e683b0bae4adeb3e970944e3de54d9298da706085'], 'looks.py': [38698, 'e114f27a7afc2803cfc768ad5d4ab36e9869642e2c69b5d1a0e6c5efe320580d'], 'mail_guard.py': [18748, 'c850b82ae669a53352cb9034bcf03c125bd55728309ec4939e7d4004b6c6f5b4'], 'media.py': [5992, 'c3e0cb4282bfd5c2e3670566916203d26e2666771c3d8ebc02f082afd4f9390e'], 'outbox.py': [7235, '6925b1ba19246b73ea1065585277dd5a63ccdc23d741dada420bb54baa866f53'], 'persona.py': [14723, '184f431b87a76ef4029d788ad8452b793ef31a2bdeb4a2ae69a908017e7b297a'], 'plugin.yaml': [783, '494acb3b55759005e0f82e069b3ae52124815206b74295f7f77565510bec3541'], 'providers.py': [44198, '957d87ce575c5a50b51378d5c8bbae3b24d93cf19d8ca8250892ef0b26e8ad75'], 'push.py': [7997, '1c1926f16f5feec809218e267fee55427926b705f5797a5ec5f88b5acbe10250'], 'report.py': [5332, '7ebc21394f5daef2a2fbbc516a08e692ed5aca77dd61ff4418ac3e59b8ac5884'], 'routes.py': [30036, 'a54bb3b8526252e0e9c6f075cd5b7dbea5bb201f9ff17eacaa63315c3a31434f'], 'routines.py': [30460, '2e806c36991da4fcd75ea853cdd107722f7137b02709c2eae99515fe23dc2fa2'], 'second_brain.py': [57177, '14bfec502973ee73863effbb444fbb9910668eab4b815d09dd01b3e0a51cb6bf'], 'second_brain/SOUL.md': [2292, '30b20649155097333d11206c5eb574d0c645dd86786a57174d2fe429298bb1c5'], 'second_brain/drop_gate.py': [1529, 'f472f2afa4fab1a18a6b1c847cbe9b04e505aedeb9288ad26cc7f7eb4f159d29'], 'second_brain/skill-analysis/SKILL.md': [3147, '11eb375446ba9b4d7488121be0b51cfb8be4cb7dd6c384e89f5dc40d71404cc0'], 'second_brain/skill-brief/SKILL.md': [4265, '5323db979126cea0cc26241a20df0ebb9e2e26cd7b2ff427936c9869316c97d2'], 'second_brain/skill-drop/SKILL.md': [6402, '45f7fd53b5ec09262f2ab226c272276420a3ff6cb15e427e53144fd91d51a83c'], 'second_brain/skill-wiki/SKILL.md': [4255, '458050eda2cc8c3f7607d6a6ceb7a93ed2b97ff2d01017100be5d42b42cea01b'], 'second_brain/skill-writes-wiki/SKILL.md': [3563, '36e0147dcf139875ae6e7cf7633f1bb330ce52d1ca5964919a357353e204e148'], 'second_brain/skill-writes/SKILL.md': [2727, 'f5aa9106c8945e84c8187e29acabc3e4db5396b63c6560247173eae48ba02168'], 'second_brain/skill/SKILL.md': [3192, 'e392bc8e60db14504e953b930bbb0fba5b3e8f4fa9fbb155dc326e0c771ffb36'], 'second_brain/template-wiki/files/AGENTS.md': [281, 'ef02abd4c2b6c5f89071748e9047e57116ff961f365effbacaf552be490ca023'], 'second_brain/template-wiki/files/CRITICAL_FACTS.md': [524, '19e778bd9d7cda3c83bf156d5489833467c7d0d2b6d87ab6fee7e796f73eeb02'], 'second_brain/template-wiki/files/Home.md': [756, 'd58ac0c298208585ce3f870e74955c58c8c47d9acff4c329c4adc2a57e0242fd'], 'second_brain/template-wiki/files/_CLAUDE.md': [7573, 'c9dfd04a52327e48cd4646f134cd64008562483d73fccd0dd535871e55bea815'], 'second_brain/template-wiki/files/boards/Personal.md': [501, '70312a5e579844c27ef3b1b877108a43d105b25157d4874a706a92c4080dccf9'], 'second_brain/template-wiki/files/boards/Work.md': [260, '9d64a901c5c2cc39d49f65d71de0bfb140f9753424b08720acdde7de7447e38c'], 'second_brain/template-wiki/files/drop/README.md': [515, '45d9cf1f2a23ce32056c22f1d80b7f9ed5ae88c345e4661acdb711faae08b7ca'], 'second_brain/template-wiki/files/index.md': [669, 'b1870281bc3935b0145423ef3d89e49ecf06e4fa70e29dabb928496cffe37bc0'], 'second_brain/template-wiki/files/log.md': [314, '7d561c2f1aa4d70efdde35511d4b7c2f1542cfcf38a1ef52550c8865893f1642'], 'second_brain/template-wiki/files/templates/Daily Note.md': [338, 'dc33e270a64747a0b0ff64acafde2ea61d948972d77bd4ff55ea280575d53b80'], 'second_brain/template-wiki/files/templates/Decision.md': [262, 'd0e33d2ae078ff74f474136e68974c8671c138aac866811b37a45ab1e54f5868'], 'second_brain/template-wiki/files/templates/Person.md': [337, '7a6e77082715c39c022d3fdd0165381ae3338a1f009ddd580be2f51cb9cf298d'], 'second_brain/template-wiki/files/templates/Project.md': [411, '6a6cec2cde96112cc6a1c70ec86ffcd86c63b5a7ed4f84ccd1f3e4cc1b12de19'], 'second_brain/template-wiki/files/templates/Source.md': [323, 'cc6dbc8b5923acda5fc33b0672daf059830c15f7fb1bbe0b1e2555d51622c651'], 'second_brain/template-wiki/files/templates/Task.md': [363, '39ddac57a4c6aff9cccefde04ba284e6672415b4b2989e97bb98f52d90554b96'], 'second_brain/template-wiki/files/templates/Weekly Review.md': [305, 'ff24533c68cffbe53952543d1d64a595e341b7af896cdc852c9e6f7c692a426c'], 'second_brain/template-wiki/files/wiki/reviews/Current Analysis.md': [406, 'acb6d52e96a13cfb731b42d2df94b830da32e90c50fd500858efbae7234fb496'], 'second_brain/template-wiki/files/wiki/tasks/README.md': [548, '7b22a3deea74c09d9083e73cf068ba9908b16950838e6b2d52654e2122b0ca4c'], 'second_brain/template-wiki/manifest.json': [1786, '20500d13bddf9e242064019fda33165f7f803c60ecec3c53e3da29a580d7d8e9'], 'second_brain/template/files/00 Inbox/Welcome.md': [605, '8e434d0d1396662bb57ef60aa2ba05ef19162e7ca5fe25ec19c4452f9522f97a'], 'second_brain/template/files/10 Projects/Example project.md': [406, '7cb0c3e700110588ef3548ae82b62a367c13d29897f3375c36ecd46059c24db9'], 'second_brain/template/files/20 Areas/Home and life.md': [203, 'bdeeb3c6081207061ad965d3ae0c3f325dbb68216cd3d0be12541e7e89d8addb'], 'second_brain/template/files/40 Knowledge/SCHEMA.md': [1906, 'ffe744f7bf6d1813a2efeabddb9e4e851d32621bc4bc8ddf185af2296ba5b20c'], 'second_brain/template/files/40 Knowledge/index.md': [153, 'c8ba198d6083d122637ec7dc982908914304ef104c00f448246ed50eee606036'], 'second_brain/template/files/40 Knowledge/log.md': [273, '513781f9f0251e86377b74d71e2b7b22bc8f6e4551273201e685a39639e040b7'], 'second_brain/template/files/AGENTS.md': [4553, '3a3833ebeefb31b98efd4aa67743f094e1ec79daae30cdfc9428265c56ffddea'], 'second_brain/template/files/Bases/Inbox.base': [285, '6ef3e1ae96a7b00a8ae3dd5c9b2ed3956045c25fc37f77fd7915507e90b1a1a9'], 'second_brain/template/files/Bases/Projects.base': [522, '1db9bd70599bcb9a252cec82624a85f452f4b19ad8f1c19789ad660c87b29f1a'], 'second_brain/template/files/CRITICAL_FACTS.md': [524, '19e778bd9d7cda3c83bf156d5489833467c7d0d2b6d87ab6fee7e796f73eeb02'], 'second_brain/template/files/Home.md': [810, 'ed367aaaf655d51c194f3e20d1fcecd218d392c2e174cdd749bbfdb8dd099c2b'], 'second_brain/template/files/Templates/Area.md': [325, '7814ced08fe0529eab9fabd30d65455407bfb7e83e88bef356791179b404f294'], 'second_brain/template/files/Templates/Daily note.md': [305, '0cbd3b8d97f7fea51fd5d799d7eb43eda09e2ef9030fa2f5edd7a0365088086c'], 'second_brain/template/files/Templates/Meeting.md': [317, 'cc526b97d34b76171fa48780d8491014d46f9a9d90d86e8fb79c855cbde62acc'], 'second_brain/template/files/Templates/Person.md': [336, 'eaf96115f9861b899b7a382997d2e820d619159f4378eacd2904ee67ae73bc48'], 'second_brain/template/files/Templates/Project.md': [355, '388173b6254b4382f510d3d35db607036162f4ec5af9e6b78c9909493db80984'], 'second_brain/template/files/Templates/Source.md': [367, '5f937ea500769906d468cd46a283e670e25ce004a8d30ff5959f437a17df433e'], 'second_brain/template/files/Templates/Weekly review.md': [671, 'ba913adfe9932e317faf5272a7e125d491f010d5a796374ff49a75d24c978337'], 'second_brain/template/files/_CLAUDE.md': [300, '6db6eeebc7fc298e9e9abd25704e6a5b3eb3aa41a7b5d820789945e174347149'], 'second_brain/template/files/index.md': [578, '48c923585727496a60cea7f1609a72b2e7e2f815841844663a6093869f1a88e4'], 'second_brain/template/files/log.md': [285, '020c27489dab9e8a771c44ae95ee1fb9f4d67de1265fd0e34233d1aed58c3677'], 'second_brain/template/manifest.json': [1924, '6a02bd9a5ce55b3e1043f650e21f4e261c91665930757d62e9ff78dfe722c526'], 'server.py': [58341, 'c70dcb7c4801cb4f6455253f7ff905a0f0f3aef294d7bf7098496d1b7486e954'], 'settings.py': [21515, 'f1581dec77e86c4ea57e6bbb171ce8e7b1b1e9e08232f24c028fb96cde2fe55b'], 'skills/autonomous-ai-agents/fleet-builder/SKILL.md': [4070, '3cfec52ade198e1aaeb423a3adff6be50ab6c3bcc984b5e0e3985b875e2c7096'], 'skills/autonomous-ai-agents/fleet-lessons-distill/SKILL.md': [2939, 'e428bd2279ed6c44a236f13679144cca411e2c567b929c6b846364815e22a0e3'], 'skills/autonomous-ai-agents/fleet-ops/SKILL.md': [3081, '858534e24197f691a3d5d15d67f909d0bad5e169669b640413d350b9c03f1ea9'], 'speech_model.py': [13477, '3dad458f80a0d9e39a1195d6d4bfad30a6b71f17367e5826b43ab308ee9bf6cd'], 'terminal_tools.py': [1694, 'daaa68d0dc09805686222c88999f522a156f002b94e22751819b77d769af8b02'], 'threads.py': [10072, 'e2d2fc9823bd407275d3cf04e63fe71e9c06cb419ac5af8358eb48a98e406fdb'], 'tools_settings.py': [17701, '56254b432959027531d647f15c446edbe9e98268c72e1ac54a425292bb160191'], 'usage.py': [22677, 'd95d47726233707a77392a7a9a06e7ca33f5b4986dcd878a81763730490d9f7e'], 'util.py': [2187, '98e7b300b1eed9fbbc6fe36ab8c5da2624ba144db44ed5a9c88a5f55ef71afc6'], 'vapid.py': [7874, '67bb7b41a99fe26df19c2a7e254079c684dd362ebcf83912bca6e250dcb3310d'], 'voice.py': [12237, '66d2bb504b8e2cee83debe837c6cf087e468ce77759afdb9c2c7bd8200833a8f'], 'webpush.py': [5950, '69092369f36356ceb6be9686f59d6e6bae6eaef405876a83cc5a736ed07ebd52']}
    raw = json.dumps(old, sort_keys=True, separators=(",", ":")).encode()
    require(hashlib.sha256(raw).hexdigest() == PIN, "review-manifest-changed")
    new = {**old, **{'data.py': [80025, '37f4bd00ea3d11466ebefba008b0ccfc0f6107016d23e270dca12431179bc0fe'], 'plugin.yaml': [783, '8599b87c12ae89db0d154f8f78e842bdde90ea2e17bc3c2b1f2bc677cb589e8b'], 'server.py': [58659, 'a470b405c5b2914c792545dd170419798aa5120a87143dc3b6bbd5b298fd048c']}}
    return old, old, new


def _predecessor(version):
    # Some protected installations skip a public version. Bind transaction
    # members and recovery to the exact previous install and its own backup.
    previous, _, target = pins()
    if version == "0.1.54":
        previous = {**previous, **{'adapter.py': [22248, 'e9d5ebec799ce30eea026394f7ea4bf81311c0b070bde4476e0b43202a83a90f'], 'connections.py': [47435, 'ea3edffb427c3d2c3bf8e465dec78e10f093746bed0ddc221e535fceaaca28e3'], 'data.py': [73662, 'cbcb535949805cbcbf792f68a51ea97a93e0519f4a49dbb6bd59e352be8d079e'], 'fleet.py': [24818, 'd0c607d614c4d2c100621000ccb7efc84d14271e1513a8872ebe1f52589b185a'], 'hermes_api.py': [17349, '6a1ffc61013cd8b5983fe7ad8b3e027a13f178b3cf7fef51d75904c063365157'], 'outbox.py': [6580, '13360b83e2d2d8ed4aadb59a65b50b11107cf468d4ab7d178cc21112bdd8ae60'], 'persona.py': [14787, '6e19f6a3d1c034a6da1da3ab61cedc97a2a121468f56da11df5098522a1feefb'], 'plugin.yaml': [783, '8a568bb64a9998b2fb316511241c86634438f731b958c698500dc6019090d042'], 'providers.py': [38656, '496e75e785714049b55e9bfc5ac358b3a71ca18465b25917ee9ce863ca428d1f'], 'routes.py': [29843, '08d31c53e9ae491e49763878178108d3d523cced4b148b23f3f584d4c05f2531'], 'routines.py': [29026, '7e308842c7e53f06bb210aab5300bce2b6d055ebd0f76617230e7f3cb42b4392'], 'server.py': [55794, '1f9e77c63ec9de5d58f9f21aefd7b7ac7a0e05e916b5b310f2a367b5a1a85c91'], 'threads.py': [8595, 'f29d31105cc85a73434cff45934e64078df3c2f04c875f50751f4943cdd3b575']}}
        encoded = json.dumps(previous, sort_keys=True, separators=(",", ":")).encode()
        require(hashlib.sha256(encoded).hexdigest() == "c43628b75f6f0d3e1c660cbbb3243dcc0d5869c3f5d554d59a60ffce78f3a137", "prior-manifest-changed")
    else:
        require(version in ("0.1.55", "0.1.56"), "unsupported-predecessor")
    return previous, target


def _stat(path: Path, *, directory=False, destination=True):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "redirected-path")
    if directory:
        require(stat.S_ISDIR(info.st_mode), "wrong-directory-type")
    else:
        require(stat.S_ISREG(info.st_mode) and (not destination or info.st_nlink == 1), "unsafe-file")
    return info


def _parents(root, path):
    _stat(root, directory=True)
    current = root
    for name in path.relative_to(root).parts:
        current /= name
        _stat(current, directory=True)


def _absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def _file(path, allowed, *, destination=True):
    meta = _stat(path, destination=destination)
    require(any(meta.st_size == pin[0] for pin in allowed), "size-drift")
    with path.open("rb") as f:
        require(os.path.samestat(meta, os.fstat(f.fileno())), "file-changed")
        content = f.read(meta.st_size + 1)
    fingerprint = [len(content), hashlib.sha256(content).hexdigest()]
    require(fingerprint in allowed, "content-drift")
    return fingerprint, content


def tree(root, alternatives, *, destination):
    """Match one complete reviewed revision. Never open an unknown entry."""
    known = {key for revision in alternatives for key in revision}
    dirs = {p.as_posix() for key in known for p in Path(key).parents}
    found = {}

    def walk(folder):
        _stat(folder, directory=True)
        for path in folder.iterdir():
            rel = path.relative_to(root).as_posix()
            if rel in dirs:
                walk(path)
            elif rel in known:
                allowed = [revision[rel] for revision in alternatives if rel in revision]
                found[rel] = _file(path, allowed, destination=destination)[0]
            else:
                # Includes stale bytecode, token files, extra directories and case aliases.
                raise Blocked("unexpected-plugin-entry")

    walk(root)
    require(found in alternatives, "partial-or-mixed-installation")
    return found


def _move(src, dst):
    """Local no-clobber move. Windows rename refuses a pre-existing destination."""
    if os.name == "nt":
        os.rename(src, dst)
    else:
        os.link(src, dst, follow_symlinks=False)
        src.unlink()


@dataclass
class Member:
    path: Path
    stage: Path
    saved: Path
    before: list | None
    after: list
    displaced: bool = False
    installed: bool = False

    def commit(self, home):
        _parents(home, self.path.parent)
        _stat(self.stage.parent, directory=True)
        _file(self.stage, [self.after])
        if self.before is not None:
            _file(self.path, [self.before])
            _move(self.path, self.saved)
            self.displaced = True
            _file(self.saved, [self.before])
        _move(self.stage, self.path)
        self.installed = True
        _file(self.path, [self.after])

    def undo(self, home):
        _parents(home, self.path.parent)
        _stat(self.stage.parent, directory=True)
        if self.installed:
            _file(self.path, [self.after])
            _move(self.path, self.stage)
        if self.displaced:
            _file(self.saved, [self.before])
            _move(self.saved, self.path)


def _clean(work, members):
    # Never delete a directory recursively or discard an unverified file.
    _stat(work, directory=True)
    for item in members:
        for path, pin in ((item.stage, item.after), (item.saved, item.before)):
            if not _absent(path):
                require(pin is not None, "unexpected-backup")
                _file(path, [pin])
                path.unlink()
    work.rmdir()


def _exclusive_update(resources, home, handoff):
    """Distinguish an active helper from work left by an interrupted process."""
    if os.name != "nt":
        return _transaction(resources, home, handoff)
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    key = hashlib.sha256(os.path.normcase(str(home)).encode()).hexdigest()
    # The open handle is the lease. Windows releases it even if the helper crashes.
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, "Local\\ChiefCommandCenter-bridge-" + key)
    error = ctypes.get_last_error()
    require(handle, "exclusive-update-unavailable")
    try:
        require(error != 183, "update-in-progress")  # ERROR_ALREADY_EXISTS
        return _transaction(resources, home, handoff)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def _recover_interruption(home, dst, work, names, old, new):
    """Only reconcile exact, complete stage/save files from this reviewed operation."""
    _stat(work, directory=True)
    members = [Member(dst / k, work / f"new-{i}", work / f"old-{i}", old[k], new[k])
               for i, k in enumerate(names)]
    known = {p.name for item in members for p in (item.stage, item.saved)}
    present = {p.name for p in work.iterdir()}
    # The process may have stopped just after mkdir or after the final verified
    # unlink. Only an exact bridge plus its matching scheduled ledger can proceed.
    if not present:
        revision = tree(dst, [old, new], destination=True)
        _file(home / SCRIPT, [revision[LEDGER]])
        work.rmdir()
        return
    require(present <= known, "unrecognized-update-work")
    revision = old.copy()
    for key, item in zip(names, members):
        item.displaced = not _absent(item.saved)
        staged = not _absent(item.stage)
        if item.displaced:
            _file(item.saved, [item.before])
        if staged:
            _file(item.stage, [item.after])
        if _absent(item.path):
            require(item.displaced and staged, "incomplete-update-work")
            del revision[key]
        else:
            revision[key] = _file(item.path, [item.before, item.after])[0]
            item.installed = revision[key] == item.after
            require(not (staged if item.installed else item.displaced), "conflicting-update-work")
    tree(dst, [revision], destination=True)
    if revision != new:
        # Restore the complete prior bridge before retrying. A fully committed .56 only needs cleanup.
        require(all(not item.installed or item.displaced for item in members), "missing-previous-file")
        for item in reversed(members):
            if item.displaced:
                item.undo(home)
        tree(dst, [old], destination=True)
    _clean(work, members)


def _transaction(resources, home, handoff):
    stamp = resources / "payload/hermes-agent/install-stamp.json"
    _parents(resources, stamp.parent)
    _stat(stamp, destination=False)
    handoff.check(json.loads(stamp.read_text(encoding="utf-8")))
    src, dst, script, work = resources / BRIDGE, home / BRIDGE, home / SCRIPT, home / WORK
    _parents(resources, src)
    _parents(home, dst)
    _parents(home, script.parent)
    require(all(_absent(p) for p in (home / "gateway.pid", script.with_suffix(".tmp"),
            dst.with_name(dst.name + ".old"), dst.with_name(dst.name + ".updating"))), "busy-or-recovery-needed")
    old, new = _predecessor(handoff.last_version)
    # Preserve the reviewed profile and scheduled ledger. Only the listed modules and version manifest change.
    packaged = {'README.md': [9253, '1004da3b6c2966660128a0f56b360ef5507b1ceb07d64a585f6db5fab824f3eb'], '__init__.py': [11633, 'a05ed8b5a5fc8c7854fb1c65d87007d5e1d22688667917866340414e4a817f6e'], 'adapter.py': [23330, 'cfda5b24a34cf93277ceb6717cdbd7e971d69a2134277543588e914f9b4fd380'], 'app_look.py': [6696, 'a5be73475685cf28a6c357a4893a4279706e192a71aba6a7e7d2ffcc0e8d0ee2'], 'bridge_token.py': [2222, 'ea6832589f27254f7022a2e53e43f2bfa9d000f03d0cf081bcdd725e27768b76'], 'changes.py': [4867, 'd03a452496d8685e4cb077192288185f4a9eea7511ad1a41bca09d01da095be5'], 'chat_state.py': [46852, 'ae6e234014545316cb47e37cb226df59e6bb7b99c944e02866c3561cf7b5776c'], 'connections.py': [48394, '69c518e40f968331982be49b547f63a7e296784b6e8012cff3eeec527956fe49'], 'data.py': [80025, '37f4bd00ea3d11466ebefba008b0ccfc0f6107016d23e270dca12431179bc0fe'], 'delivery.py': [2879, '22e1b055a78ae9c610c7fddcd505b83bad39f37d626de2310d60224bd2af7237'], 'fleet.py': [27783, 'd0c8454c3bca0bfc813f592c510fd8c2cd88f0a30106fc66207528fbe2244269'], 'google_local.py': [15595, '84209296737386cca193a4bef1a45632da76e0a71e5efa0f2c77baf946f15439'], 'hermes_api.py': [19544, 'cb4d0f74082390f59880defb68adade3718092e3b8d732b7b06f6fbf4d53a2b9'], 'identity.py': [2251, '1da08e30cba23c5bb551de6cee12e2c3a89bd83004899f4690189ff627d27c9f'], 'learning.py': [9396, 'f3dd808e73f4ee6237dc62f39a0ab431dba5f7a51d29a7743f24c975cb2ec823'], 'ledger/learning_ledger.py': [63700, '5fbe2d2b83781042a8ed63d05504386f8a32f3dc6d9e3269bf31b5403f4b538f'], 'local_ai.py': [18038, 'ddd7d197a6c9a4e7832bd38e683b0bae4adeb3e970944e3de54d9298da706085'], 'looks.py': [38698, 'e114f27a7afc2803cfc768ad5d4ab36e9869642e2c69b5d1a0e6c5efe320580d'], 'mail_guard.py': [18748, 'c850b82ae669a53352cb9034bcf03c125bd55728309ec4939e7d4004b6c6f5b4'], 'media.py': [5992, 'c3e0cb4282bfd5c2e3670566916203d26e2666771c3d8ebc02f082afd4f9390e'], 'outbox.py': [7235, '6925b1ba19246b73ea1065585277dd5a63ccdc23d741dada420bb54baa866f53'], 'persona.py': [14723, '184f431b87a76ef4029d788ad8452b793ef31a2bdeb4a2ae69a908017e7b297a'], 'plugin.yaml': [783, '8599b87c12ae89db0d154f8f78e842bdde90ea2e17bc3c2b1f2bc677cb589e8b'], 'providers.py': [44198, '957d87ce575c5a50b51378d5c8bbae3b24d93cf19d8ca8250892ef0b26e8ad75'], 'push.py': [7997, '1c1926f16f5feec809218e267fee55427926b705f5797a5ec5f88b5acbe10250'], 'report.py': [5332, '7ebc21394f5daef2a2fbbc516a08e692ed5aca77dd61ff4418ac3e59b8ac5884'], 'routes.py': [30036, 'a54bb3b8526252e0e9c6f075cd5b7dbea5bb201f9ff17eacaa63315c3a31434f'], 'routines.py': [30460, '2e806c36991da4fcd75ea853cdd107722f7137b02709c2eae99515fe23dc2fa2'], 'second_brain.py': [57177, '14bfec502973ee73863effbb444fbb9910668eab4b815d09dd01b3e0a51cb6bf'], 'second_brain/SOUL.md': [2292, '30b20649155097333d11206c5eb574d0c645dd86786a57174d2fe429298bb1c5'], 'second_brain/drop_gate.py': [1529, 'f472f2afa4fab1a18a6b1c847cbe9b04e505aedeb9288ad26cc7f7eb4f159d29'], 'second_brain/skill-analysis/SKILL.md': [3147, '11eb375446ba9b4d7488121be0b51cfb8be4cb7dd6c384e89f5dc40d71404cc0'], 'second_brain/skill-brief/SKILL.md': [4265, '5323db979126cea0cc26241a20df0ebb9e2e26cd7b2ff427936c9869316c97d2'], 'second_brain/skill-drop/SKILL.md': [6402, '45f7fd53b5ec09262f2ab226c272276420a3ff6cb15e427e53144fd91d51a83c'], 'second_brain/skill-wiki/SKILL.md': [4255, '458050eda2cc8c3f7607d6a6ceb7a93ed2b97ff2d01017100be5d42b42cea01b'], 'second_brain/skill-writes-wiki/SKILL.md': [3563, '36e0147dcf139875ae6e7cf7633f1bb330ce52d1ca5964919a357353e204e148'], 'second_brain/skill-writes/SKILL.md': [2727, 'f5aa9106c8945e84c8187e29acabc3e4db5396b63c6560247173eae48ba02168'], 'second_brain/skill/SKILL.md': [3192, 'e392bc8e60db14504e953b930bbb0fba5b3e8f4fa9fbb155dc326e0c771ffb36'], 'second_brain/template-wiki/files/AGENTS.md': [281, 'ef02abd4c2b6c5f89071748e9047e57116ff961f365effbacaf552be490ca023'], 'second_brain/template-wiki/files/CRITICAL_FACTS.md': [524, '19e778bd9d7cda3c83bf156d5489833467c7d0d2b6d87ab6fee7e796f73eeb02'], 'second_brain/template-wiki/files/Home.md': [756, 'd58ac0c298208585ce3f870e74955c58c8c47d9acff4c329c4adc2a57e0242fd'], 'second_brain/template-wiki/files/_CLAUDE.md': [7573, 'c9dfd04a52327e48cd4646f134cd64008562483d73fccd0dd535871e55bea815'], 'second_brain/template-wiki/files/boards/Personal.md': [501, '70312a5e579844c27ef3b1b877108a43d105b25157d4874a706a92c4080dccf9'], 'second_brain/template-wiki/files/boards/Work.md': [260, '9d64a901c5c2cc39d49f65d71de0bfb140f9753424b08720acdde7de7447e38c'], 'second_brain/template-wiki/files/drop/README.md': [515, '45d9cf1f2a23ce32056c22f1d80b7f9ed5ae88c345e4661acdb711faae08b7ca'], 'second_brain/template-wiki/files/index.md': [669, 'b1870281bc3935b0145423ef3d89e49ecf06e4fa70e29dabb928496cffe37bc0'], 'second_brain/template-wiki/files/log.md': [314, '7d561c2f1aa4d70efdde35511d4b7c2f1542cfcf38a1ef52550c8865893f1642'], 'second_brain/template-wiki/files/templates/Daily Note.md': [338, 'dc33e270a64747a0b0ff64acafde2ea61d948972d77bd4ff55ea280575d53b80'], 'second_brain/template-wiki/files/templates/Decision.md': [262, 'd0e33d2ae078ff74f474136e68974c8671c138aac866811b37a45ab1e54f5868'], 'second_brain/template-wiki/files/templates/Person.md': [337, '7a6e77082715c39c022d3fdd0165381ae3338a1f009ddd580be2f51cb9cf298d'], 'second_brain/template-wiki/files/templates/Project.md': [411, '6a6cec2cde96112cc6a1c70ec86ffcd86c63b5a7ed4f84ccd1f3e4cc1b12de19'], 'second_brain/template-wiki/files/templates/Source.md': [323, 'cc6dbc8b5923acda5fc33b0672daf059830c15f7fb1bbe0b1e2555d51622c651'], 'second_brain/template-wiki/files/templates/Task.md': [363, '39ddac57a4c6aff9cccefde04ba284e6672415b4b2989e97bb98f52d90554b96'], 'second_brain/template-wiki/files/templates/Weekly Review.md': [305, 'ff24533c68cffbe53952543d1d64a595e341b7af896cdc852c9e6f7c692a426c'], 'second_brain/template-wiki/files/wiki/reviews/Current Analysis.md': [406, 'acb6d52e96a13cfb731b42d2df94b830da32e90c50fd500858efbae7234fb496'], 'second_brain/template-wiki/files/wiki/tasks/README.md': [548, '7b22a3deea74c09d9083e73cf068ba9908b16950838e6b2d52654e2122b0ca4c'], 'second_brain/template-wiki/manifest.json': [1786, '20500d13bddf9e242064019fda33165f7f803c60ecec3c53e3da29a580d7d8e9'], 'second_brain/template/files/00 Inbox/Welcome.md': [605, '8e434d0d1396662bb57ef60aa2ba05ef19162e7ca5fe25ec19c4452f9522f97a'], 'second_brain/template/files/10 Projects/Example project.md': [406, '7cb0c3e700110588ef3548ae82b62a367c13d29897f3375c36ecd46059c24db9'], 'second_brain/template/files/20 Areas/Home and life.md': [203, 'bdeeb3c6081207061ad965d3ae0c3f325dbb68216cd3d0be12541e7e89d8addb'], 'second_brain/template/files/40 Knowledge/SCHEMA.md': [1906, 'ffe744f7bf6d1813a2efeabddb9e4e851d32621bc4bc8ddf185af2296ba5b20c'], 'second_brain/template/files/40 Knowledge/index.md': [153, 'c8ba198d6083d122637ec7dc982908914304ef104c00f448246ed50eee606036'], 'second_brain/template/files/40 Knowledge/log.md': [273, '513781f9f0251e86377b74d71e2b7b22bc8f6e4551273201e685a39639e040b7'], 'second_brain/template/files/AGENTS.md': [4553, '3a3833ebeefb31b98efd4aa67743f094e1ec79daae30cdfc9428265c56ffddea'], 'second_brain/template/files/Bases/Inbox.base': [285, '6ef3e1ae96a7b00a8ae3dd5c9b2ed3956045c25fc37f77fd7915507e90b1a1a9'], 'second_brain/template/files/Bases/Projects.base': [522, '1db9bd70599bcb9a252cec82624a85f452f4b19ad8f1c19789ad660c87b29f1a'], 'second_brain/template/files/CRITICAL_FACTS.md': [524, '19e778bd9d7cda3c83bf156d5489833467c7d0d2b6d87ab6fee7e796f73eeb02'], 'second_brain/template/files/Home.md': [810, 'ed367aaaf655d51c194f3e20d1fcecd218d392c2e174cdd749bbfdb8dd099c2b'], 'second_brain/template/files/Templates/Area.md': [325, '7814ced08fe0529eab9fabd30d65455407bfb7e83e88bef356791179b404f294'], 'second_brain/template/files/Templates/Daily note.md': [305, '0cbd3b8d97f7fea51fd5d799d7eb43eda09e2ef9030fa2f5edd7a0365088086c'], 'second_brain/template/files/Templates/Meeting.md': [317, 'cc526b97d34b76171fa48780d8491014d46f9a9d90d86e8fb79c855cbde62acc'], 'second_brain/template/files/Templates/Person.md': [336, 'eaf96115f9861b899b7a382997d2e820d619159f4378eacd2904ee67ae73bc48'], 'second_brain/template/files/Templates/Project.md': [355, '388173b6254b4382f510d3d35db607036162f4ec5af9e6b78c9909493db80984'], 'second_brain/template/files/Templates/Source.md': [367, '5f937ea500769906d468cd46a283e670e25ce004a8d30ff5959f437a17df433e'], 'second_brain/template/files/Templates/Weekly review.md': [671, 'ba913adfe9932e317faf5272a7e125d491f010d5a796374ff49a75d24c978337'], 'second_brain/template/files/_CLAUDE.md': [300, '6db6eeebc7fc298e9e9abd25704e6a5b3eb3aa41a7b5d820789945e174347149'], 'second_brain/template/files/index.md': [578, '48c923585727496a60cea7f1609a72b2e7e2f815841844663a6093869f1a88e4'], 'second_brain/template/files/log.md': [285, '020c27489dab9e8a771c44ae95ee1fb9f4d67de1265fd0e34233d1aed58c3677'], 'second_brain/template/manifest.json': [1924, '6a02bd9a5ce55b3e1043f650e21f4e261c91665930757d62e9ff78dfe722c526'], 'server.py': [58659, 'a470b405c5b2914c792545dd170419798aa5120a87143dc3b6bbd5b298fd048c'], 'settings.py': [21515, 'f1581dec77e86c4ea57e6bbb171ce8e7b1b1e9e08232f24c028fb96cde2fe55b'], 'skills/autonomous-ai-agents/fleet-builder/SKILL.md': [4070, '3cfec52ade198e1aaeb423a3adff6be50ab6c3bcc984b5e0e3985b875e2c7096'], 'skills/autonomous-ai-agents/fleet-lessons-distill/SKILL.md': [2939, 'e428bd2279ed6c44a236f13679144cca411e2c567b929c6b846364815e22a0e3'], 'skills/autonomous-ai-agents/fleet-ops/SKILL.md': [3081, '858534e24197f691a3d5d15d67f909d0bad5e169669b640413d350b9c03f1ea9'], 'speech_model.py': [13477, '3dad458f80a0d9e39a1195d6d4bfad30a6b71f17367e5826b43ab308ee9bf6cd'], 'terminal_tools.py': [1694, 'daaa68d0dc09805686222c88999f522a156f002b94e22751819b77d769af8b02'], 'threads.py': [10072, 'e2d2fc9823bd407275d3cf04e63fe71e9c06cb419ac5af8358eb48a98e406fdb'], 'tools_settings.py': [17701, '56254b432959027531d647f15c446edbe9e98268c72e1ac54a425292bb160191'], 'usage.py': [22677, 'd95d47726233707a77392a7a9a06e7ca33f5b4986dcd878a81763730490d9f7e'], 'util.py': [2187, '98e7b300b1eed9fbbc6fe36ab8c5da2624ba144db44ed5a9c88a5f55ef71afc6'], 'vapid.py': [7927, 'e1f37a0de066f62eb1b100b6ae51e15e1a9a204bb7962c0b0c7a604a12dcdc35'], 'voice.py': [12199, 'ddcea0e7e4869b9e1409a929534db55dfa5dcf3396b80b21e357fd2e58ccc046'], 'webpush.py': [6033, '08cd043b1ca852d5c2704164d3ed1f7e16a9e796e22bc36c308bf354515a2418']}
    names = ('adapter.py', 'connections.py', 'data.py', 'fleet.py', 'hermes_api.py', 'outbox.py', 'persona.py', 'providers.py', 'routes.py', 'routines.py', 'server.py', 'threads.py', 'plugin.yaml') if handoff.last_version == "0.1.54" else ('data.py', 'server.py', 'plugin.yaml')
    require(all(packaged[k] == new[k] for k in names), "manifest-mismatch")
    tree(src, [packaged], destination=False)
    require(old.keys() == new.keys() and {k for k in old if old[k] != new[k]} == set(names), "unapproved-delta")
    if not _absent(work):
        require(handoff.last_version in ("0.1.54", "0.1.55"), "busy-or-recovery-needed")
        _file(script, [old[LEDGER]])
        _recover_interruption(home, dst, work, names, old, new)
    current = tree(dst, [old, new], destination=True)
    _file(script, [current[LEDGER]])
    if current == new:
        return 0
    require(handoff.last_version in ("0.1.54", "0.1.55"), "baseline-rollback")

    changes = [(name, dst / name) for name in names]
    members = []
    work.mkdir(mode=0o700)  # Reconcile a hard interruption only under an exclusive lease.
    try:
        for i, (name, target) in enumerate(changes):
            item = Member(target, work / f"new-{i}", work / f"old-{i}", old.get(name), new[name])
            members.append(item)
            _, content = _file(src / name, [item.after], destination=False)
            with item.stage.open("xb") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
        tree(dst, [old], destination=True)
        for item in members:
            item.commit(home)
        tree(dst, [new], destination=True)
        _file(script, [new[LEDGER]])
    except Exception:
        failed = False
        for item in reversed(members):
            if item.displaced or item.installed:
                try:
                    item.undo(home)
                except Exception:
                    failed = True
        require(not failed, "recovery-needed")
        _clean(work, members)
        raise
    _clean(work, members)
    return len(members)


"""Append only to the reviewed transaction when building the isolated MSIX overlay."""

import sys
from pathlib import PureWindowsPath


def _json(path, limit):
    _stat(path)
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    require(len(raw) <= limit, "metadata-too-large")

    def exact(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate-metadata")
        return obj

    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=exact)
    require(isinstance(data, dict), "invalid-metadata")
    return data


def _local(path):
    require(path.is_absolute() and ".." not in path.parts, "invalid-path")
    if os.name == "nt":
        require(re.fullmatch("[A-Za-z]:", path.drive) and ":" not in str(path)[2:], "non-local-path")
        import ctypes

        require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3, "fixed-local-drive-required")
    _parents(Path(path.anchor), path)


def _plain_digest(path):
    meta = _stat(path)
    with path.open("rb") as stream:
        require(os.path.samestat(meta, os.fstat(stream.fileno())), "snapshot-changed")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checkpoint(desktop):
    version = desktop.get("lastVersion")
    require(version in ("0.1.54", "0.1.55"), "unexpected-previous-version")
    return f"pre-update-{version}-to-0.1.56"


def _backup(desktop):
    base = Path(desktop["backupDir"])
    folder = base / _checkpoint(desktop)
    _local(folder)
    receipt = _json(folder / "backup-receipt.json", 4096)
    require(set(receipt) == {"version", "target", "file", "sha256", "verified"}
            and receipt["version"] == desktop["lastVersion"] and receipt["target"] == "0.1.56"
            and receipt["verified"] is True and re.fullmatch("[0-9a-f]{64}", receipt["sha256"]), "invalid-backup-receipt")
    name = receipt["file"]
    require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.() -]{0,160}\.chiefbackup", name)
            and not PureWindowsPath(name).is_reserved() and ".." not in name, "invalid-backup-leaf")
    archive = folder / name
    info = _stat(archive)
    require(info.st_size > 0, "empty-backup")
    with archive.open("rb") as f:
        require(os.path.samestat(info, os.fstat(f.fileno())), "backup-changed")
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    require(actual == receipt["sha256"], "backup-digest-mismatch")


def _prepare(resources, local, expected_home, bridge_port, ui_port):
    _local(local)
    app = local / "ChiefCommandCenter/app"
    home = local / "hermes/profiles/chief"
    require(expected_home == home and home.is_absolute(), "profile-mismatch")
    _parents(local, home)
    _parents(local, app)
    desktop = _json(app / "desktop.json", 1024 * 1024)
    require(desktop.get("setup53") == "protected", "protected-setup-required")
    require(desktop.get("adopted") is True and desktop.get("sharedGatewayLock") is True
            and Path(desktop["hermesRoot"]) == home.parent.parent
            and desktop.get("ownLedger") is False, "adopted-profile-required")
    require(all(type(p) is int and 0 < p < 65536 for p in (ui_port, bridge_port))
            and ui_port != bridge_port and desktop["ports"]["bridge"] == bridge_port
            and desktop["ports"]["ui"] == ui_port, "port-mismatch")
    require(_absent(app / "restore/restore-journal.json")
            and _absent(app / "adopt-token.txt") and _absent(app / "backup-running.json")
            and _absent(home / "gateway.pid"), "busy-or-recovery-needed")
    old = desktop["lastVersion"] in ("0.1.54", "0.1.55")
    if old:
        _backup(desktop)
        folder = Path(desktop["backupDir"]) / _checkpoint(desktop)
        frozen = _json(folder / "source-state.json", 4096)
        require(frozen["archive"] == _json(folder / "backup-receipt.json", 4096)["sha256"]
                and frozen["desktop"] == _plain_digest(app / "desktop.json")
                and frozen["settings"] == _plain_digest(app / "settings.json"), "pre-update-snapshot-changed")
    session = Handoff(
        packaged_version="0.1.56", last_version=desktop["lastVersion"],
        healthy_version=desktop["healthyVersion"], last_hermes=desktop["lastHermes"],
        provision_key=desktop["provisionKey"], schema=desktop["dataSchema"],
        own_ledger=desktop["ownLedger"], installation_verified=True, profile_verified=True,
        exclusive_shutdown=True, backup_verified=True, restore_pending=False, ports_unchanged=True,
    )
    return _exclusive_update(resources, home, session)


def _main():
    # Only the MSIX resources path is eligible. There is no source, target or alternate mode argument.
    require(os.name == "nt" and sys.flags.isolated and sys.flags.no_site and len(sys.argv) == 3,
            "packaged-desktop-required")
    package = "ChiefCommandCenter_0.1.56.0_x64__r5zc1yrh12rm4"
    resources = Path(__file__).resolve().parents[1]
    require(resources.parts[-4:] == ("WindowsApps", package, "app", "resources")
            and Path(__file__).resolve() == resources / "python/chief_upgrade.py"
            and Path(sys.executable).resolve().is_relative_to(resources / "payload"), "package-mismatch")
    import ctypes

    identity = ctypes.create_unicode_buffer(256)
    size = ctypes.c_uint(len(identity))
    require(ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(size), identity) == 0
            and identity.value == package, "package-identity-unavailable")
    return _prepare(resources, Path(os.environ["LOCALAPPDATA"]), Path(os.environ["HERMES_HOME"]),
                    int(sys.argv[1]), int(sys.argv[2]))


if __name__ == "__main__":
    try:
        result = {"ok": True, "changed": _main()}
    except Blocked as error:
        result = {"ok": False, "error": str(error)}
    except Exception:
        result = {"ok": False, "error": "update-blocked"}
    print(json.dumps(result))
    sys.exit(0 if result["ok"] else 1)
