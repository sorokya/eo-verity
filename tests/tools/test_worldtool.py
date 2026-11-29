"""verity-worldtool (client/tools/verity_worldtool.py; docs/server/EOSERV_IMPORT.md 8.3, 10.2): the pub re-split, the
INI files as EOSERV reads them, each converted server pub as the original's loader reads it, the report's issues and
exit codes, and verify. Every fixture is written by tests/tools/import_fixtures/world.py; nothing comes from the
licensed game data."""

import contextlib
import io
import json
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
sys.path.insert(0, os.path.join(HERE, "import_fixtures"))

import verity_worldtool  # noqa: E402
import world  # noqa: E402
from worldimport import eo, pubs, serverpubs  # noqa: E402
from worldimport.eoserv_config import Config, ConfigError, tdparse, to_int  # noqa: E402

GOLDEN = os.path.join(REPO, "tests", "fixtures", "import", "world")


def run_tool(*args):
    """The tool's main in process: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = verity_worldtool.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="worldtool-test-")
        self.base = os.path.join(self.tmp, "base")
        self.src = os.path.join(self.tmp, "eoserv")
        self.to = os.path.join(self.tmp, "out")
        world.make_base(self.base)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def source(self, kind="eoserv"):
        world.make_eoserv(self.src, kind)

    def write(self, rel, text):
        world.write_text(os.path.join(self.src, rel), text)

    def run_import(self, *extra, kind="eoserv"):
        code, out, err = run_tool("import", "--source", kind, "--from", self.src, "--base", self.base, "--to",
                                  self.to, "--report", "json", *extra)
        report = json.loads(out) if out.strip() else None
        return code, report, err

    def issues(self, report, code):
        return [i for i in report["issues"] if i["code"] == code]

    def read(self, rel):
        with open(os.path.join(self.to, rel), "rb") as handle:
            return handle.read()


class NumberTest(unittest.TestCase):
    def test_round_trip_and_limits(self):
        for width in (1, 2, 3, 4):
            for value in (0, 1, 252, 253, eo.MAX[width]):
                if value <= eo.MAX[width]:
                    self.assertEqual(eo.decode(eo.encode(value, width)), value)
        self.assertEqual(eo.encode(0, 2), bytes([1, 254]))
        self.assertEqual(eo.encode(253, 2), bytes([1, 2]))
        self.assertEqual((eo.MAX[1], eo.MAX[2], eo.MAX[3]), (252, 64008, 16194276))
        with self.assertRaises(ValueError):
            eo.encode(253, 1)

    def test_decode_stops_at_254_and_0(self):
        self.assertEqual(eo.decode(bytes([5, 254, 9])), 4)
        self.assertEqual(eo.decode(bytes([5, 0, 9])), 4)


class ConfigTest(unittest.TestCase):
    """EOSERV's Config::Read and util::tdparse, one line form at a time."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="worldtool-config-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, files):
        for rel, text in files.items():
            world.write_text(os.path.join(self.tmp, rel), text)
        config = Config(self.tmp)
        config.read("main.ini")
        return config

    def test_line_forms(self):
        c = self.config({"main.ini": "  # a comment\n\nno equals sign\nKey=value\n  Spaced   =   both sides  \n"
                                     "Empty =\nTabs\t=\tx\\ty\\\\z\\q\nKey = later wins\nEq = a=b\r\n"})
        self.assertEqual(c.get("Key"), "later wins")
        self.assertEqual(c.get("Spaced"), "both sides")
        self.assertEqual(c.get("Empty"), "")
        self.assertEqual(c.get("Tabs"), "x\ty\\z\\q")
        self.assertEqual(c.get("Eq"), "a=b")
        self.assertNotIn("no equals sign", c.values)
        self.assertEqual(list(c.values)[0], "Key")  # a key keeps the place it first appeared at

    def test_includes(self):
        c = self.config({"main.ini": "A = 1\nINCLUDE = ./sub/one.ini\nINCLUDE_NOWARN = ./sub/missing.ini\nC = 3\n",
                         "sub/one.ini": "A = 2\nB = 2\n"})
        self.assertEqual((c.get("A"), c.get("B"), c.get("C")), ("2", "2", "3"))
        self.assertEqual(c.where["A"], "sub/one.ini")
        with self.assertRaises(ConfigError):
            self.config({"main.ini": "REQUIRE = ./nowhere.ini\n"})

    def test_long_line_is_read_in_pieces(self):
        c = self.config({"main.ini": "Long = " + "x" * 5000 + "\n"})
        self.assertEqual(len(c.get("Long")), 4095 - len("Long = "))

    def test_numbers(self):
        self.assertEqual(tdparse("1k"), 1000.0)
        self.assertEqual(tdparse("10%"), 0.1)
        self.assertEqual(tdparse("5m"), 300.0)
        self.assertEqual(tdparse("250ms"), 0.25)
        self.assertEqual(tdparse(" 3 "), 3.0)
        self.assertEqual(tdparse("-2.5"), -2.5)
        self.assertEqual(tdparse("1h30m"), 5400.0)
        self.assertEqual(to_int("2.9"), 2)
        self.assertEqual(to_int("-2.9"), -2)
        self.assertEqual(to_int("abc"), 0)


class PubTest(Folder):
    def test_resplit_into_the_clients_parts(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        part1, part2 = self.read("pub/dat001.eif"), self.read("pub/dat002.eif")
        self.assertFalse(os.path.exists(os.path.join(self.to, "pub", "dat003.eif")))
        with open(os.path.join(self.src, "data", "pub", "dat001.eif"), "rb") as handle:
            source = handle.read()
        self.assertEqual(part1[:10], source[:10])  # the header (rid, count, version) in every part
        self.assertEqual(part2[:10], source[:10])
        self.assertEqual(part1[10:] + part2[10:], source[10:])  # the records, joined again, are the source's
        kind = pubs.KINDS["eif"]
        joined = pubs.read_source(kind, os.path.join(self.to, "pub", "dat001.eif"))
        self.assertEqual(len(joined.records), world.ITEMS)
        self.assertEqual(pubs.check_parts(os.path.join(self.to, "pub")), [])
        self.assertEqual(report["counts"]["eif"], {"read": 1000, "written": 1000, "skipped": 0})

    def test_source_in_parts_and_the_eof_record(self):
        self.source()
        enf = pubs.read_source(pubs.KINDS["enf"], os.path.join(self.src, "data", "pub", "dtn001.enf"))
        self.assertEqual(len(enf.parts_read), 2)  # written five a part
        self.assertEqual([enf.name_of(i) for i in range(len(enf.records))], [n for n, _, _ in world.NPCS])
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        ecf = pubs.read_source(pubs.KINDS["ecf"], os.path.join(self.to, "pub", "dat001.ecf"))
        self.assertEqual(ecf.name_of(len(ecf.records) - 1), b"eof")  # kept: the header's count decides
        with open(os.path.join(GOLDEN, "world-map.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pub_counts"]["ecf"], 3)  # the game's classes, without it

    def test_classes_250_a_part(self):
        folder = os.path.join(self.tmp, "classes")
        world.write_pub(folder, "dat001.ecf", "ecf", [world.record("ecf", f"C{i}".encode()) for i in range(600)])
        pub = pubs.read_source(pubs.KINDS["ecf"], os.path.join(folder, "dat001.ecf"))
        parts = pubs.split(pub)
        self.assertEqual(len(parts), 3)
        out = os.path.join(self.tmp, "classes-out")
        os.makedirs(out)
        pubs.write_parts(pub, out)
        self.assertEqual(pubs.check_parts(out), [])

    def test_check_parts_is_the_servers_rule(self):
        folder = os.path.join(self.tmp, "pub03")
        world.write_pub(folder, "dat001.eif", "eif", [world.record("eif", b"x")] * 1000)  # one part of 1,000
        self.assertEqual(len(pubs.check_parts(folder)), 1)
        self.assertIn("1000 records, and the 0.0.28 client reads 900", pubs.check_parts(folder)[0])
        world.write_pub(folder, "dat001.eif", "eif", [world.record("eif", b"x")] * 800, per_file=400)
        self.assertIn("400 records", pubs.check_parts(folder)[0])  # a part before the last must be full
        with open(os.path.join(folder, "dat001.eif"), "r+b") as handle:  # a count past what the parts hold
            handle.seek(7)
            handle.write(eo.encode(900, 2))
        os.remove(os.path.join(folder, "dat002.eif"))
        self.assertIn("the header counts 900 records, the parts hold 400", pubs.check_parts(folder)[0])

    def test_unreadable_source_pubs(self):
        self.source()
        path = os.path.join(self.src, "data", "pub", "dsl001.esf")
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data[:-20])  # the last record cut short
        code, report, _ = self.run_import()
        self.assertEqual(code, 1)
        self.assertEqual(self.issues(report, "source_unreadable")[0]["file"], "data/pub/dsl001.esf")
        self.assertFalse(os.path.exists(self.to))

    def test_part_too_large_to_send(self):
        self.source()
        big = [world.record("eif", b"n" * 200) for _ in range(300)]  # 260 bytes a record: 78,000 in one part
        world.write_pub(os.path.join(self.src, "data", "pub"), "dat001.eif", "eif", big)
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        self.assertEqual(self.issues(report, "part_too_large_to_send")[0]["file"], "dat001.eif")


class ServerPubTest(unittest.TestCase):
    def test_each_file_reads_back_as_written(self):
        shops = [serverpubs.Shop(1), serverpubs.Shop(2, b"Potions", 1, 2, 3, [serverpubs.Trade(2, 100, 50, 4)],
                                                    [serverpubs.Craft(4, [(2, 5), (3, 1), (0, 0), (0, 0)])])]
        self.assertEqual(serverpubs.read_shops(serverpubs.write_shops(shops)), shops)
        masters = [serverpubs.Master(1, b"M", skills=[serverpubs.Skill(3, 5, 2, 2000, [7, 0, 0, 0],
                                                                       [0, 12, 4, 0, 0, 0])])]
        self.assertEqual(serverpubs.read_masters(serverpubs.write_masters(masters)), masters)
        inns = [serverpubs.Inn(0, b"Home", (1, 2, 3), (1, 2, 3), 10, (4, 5, 6)),
                serverpubs.Inn(2, b"Aeven", (2, 5, 6), (2, 7, 7), questions=[b"Q1", b"", b"Q3"],
                               answers=[b"A1", b"", b"A3"])]
        self.assertEqual(serverpubs.read_inns(serverpubs.write_inns(inns)), inns)
        drops = {3: [serverpubs.Drop(1, 1, 10, 63000)], 9: [serverpubs.Drop(2, 1, 1, 10), serverpubs.Drop(4, 2, 3, 5)]}
        self.assertEqual(serverpubs.read_drops(serverpubs.write_drops(drops)), drops)
        talk = [serverpubs.Talk(8, 90, [b"Beh", b"Behhh"])]
        self.assertEqual(serverpubs.read_talk(serverpubs.write_talk(talk)), talk)

    def test_the_loaders_own_end_rule(self):
        # The loaders stop when 9 bytes or fewer are left (Shopvalues.cpp: while (data.Length() > 9)), so a last
        # shop with no name and no trades is not loaded; the import never ends a file with one.
        shops = [serverpubs.Shop(1, b"First", trades=[serverpubs.Trade(1, 1, 1, 1)]), serverpubs.Shop(2)]
        self.assertEqual(len(serverpubs.read_shops(serverpubs.write_shops(shops))), 1)
        self.assertIsNone(serverpubs.read_shops(b"EIDxxxx"))


class ImportTest(Folder):
    def test_exit_codes_and_modes(self):
        self.source()
        code, report, err = self.run_import("--check")
        self.assertEqual((code, report["exit_code"], report["result"], report["mode"]), (3, 3, "loss", "check"))
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--dry-run")
        self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--dry-run", "--accept-loss")
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(self.to))  # a dry run writes nothing
        code, report, _ = self.run_import()
        self.assertEqual(code, 3)  # losses stop the run before anything is written
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual((code, report["result"]), (0, "loss"))
        self.assertTrue(os.path.isfile(os.path.join(self.to, "import", "world-map.json")))
        code, _, err = self.run_import("--accept-loss")
        self.assertEqual(code, 4)  # never into a folder that is not empty
        self.assertIn("not empty", err)

    def test_wrong_arguments_and_sources(self):
        self.source()
        code, _, _ = run_tool("import", "--source", "eoserv")
        self.assertEqual(code, 2)
        code, _, _ = run_tool("import", "--source", "reoserv", "--from", self.src, "--base", self.base, "--to",
                              self.to)
        self.assertEqual(code, 2)
        code, _, _ = run_tool("import", "--source", "eoserv", "--from", self.src, "--base", self.tmp, "--to", self.to)
        self.assertEqual(code, 2)  # --base is no GameServer folder
        empty = os.path.join(self.tmp, "nothing")
        os.makedirs(empty)
        code, _, err = run_tool("import", "--source", "eoserv", "--from", empty, "--base", self.base, "--to", self.to)
        self.assertEqual(code, 5)
        code, report, _ = self.run_import(kind="etheos")  # an EOSERV folder given as etheos
        self.assertEqual(code, 5)
        self.assertEqual(report["issues"][0]["code"], "schema_unknown")

    def test_the_new_folder(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        self.assertEqual(self.read("pub/dbb001.ebf"), b"EBFbase boards")  # the base's own files stay
        self.assertEqual(self.read("config/serial.ini"), b"serial=base\r\n")
        self.assertEqual(self.read("quests/00001.txt")[:4], b"Main")  # --quests skip: the base's quests
        self.assertTrue(os.path.isfile(os.path.join(self.to, "quests-source", "00001.eqf")))
        self.assertEqual(sorted(os.listdir(os.path.join(self.to, "maps"))), ["00001.emf", "00002.emf"])
        self.assertEqual(report["counts"]["maps"], {"read": 3, "written": 2, "skipped": 1})
        self.assertFalse(os.path.exists(os.path.join(self.to, "pub", "dat003.eif")))
        self.assertEqual(self.read("pub/ttd001.etf"), b"ETF")  # EOSERV has no npc talk
        self.assertEqual(report["quests"]["skipped"], 1)
        self.assertEqual(self.issues(report, "quest_not_carried")[0]["file"], "data/quests/00001.eqf")
        self.assertEqual(run_tool("verify", "--server", self.to)[0], 0)

    def test_world_map_matches_the_golden_file(self):
        # tests/fixtures/import/world/world-map.json is the database import's input for this world (lane A).
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        with open(os.path.join(GOLDEN, "world-map.json"), encoding="utf-8") as handle:
            golden = json.load(handle)
        self.assertEqual(json.loads(self.read("import/world-map.json")), golden)
        self.assertEqual(golden["format"], 1)

    def test_the_report_holds_no_secret(self):
        self.source()
        report_file = os.path.join(self.tmp, "report.json")
        code, report, _ = self.run_import("--accept-loss", "--report-file", report_file)
        with open(report_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(json.loads(text), report)
        self.assertNotIn("not-for-the-report", text)
        self.assertNotIn("PasswordSalt", text)
        lost = self.issues(report, "config_not_carried")[0]["lost"]
        self.assertEqual(lost, ["Host", "TimedSave"])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(report_file).st_mode), 0o600)


class ShopTest(Folder):
    def shops(self):
        return serverpubs.read_shops(self.read("pub/dts001.esf"))

    def test_version_2_by_vendor_id(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        shops = self.shops()
        self.assertEqual([s.vendor for s in shops], [1, 2, 3, 4, 5])  # vendor V at index V - 1
        potion = shops[2]
        self.assertEqual(potion.name, b"Potion Shop")
        self.assertEqual([(t.item, t.buy, t.sell, t.max_amount) for t in potion.trades],
                         [(2, 100, 50, 100), (3, 200, 100, 100), (4, 16194276, 10, 100)])
        self.assertEqual(potion.crafts[0].ingredients, [(2, 5), (3, 1), (0, 0), (0, 0)])
        self.assertEqual(shops[4].trades[0].buy, 1000)  # "1k"
        self.assertEqual(shops[0].trades, [])
        clamped = {(i["field"], i["value"], i["used"]) for i in self.issues(report, "value_clamped")}
        self.assertIn(("MaxShopBuy", 250, 100), clamped)
        self.assertIn(("buy price", 20000000, 16194276), clamped)

    def test_version_1_by_npc_id(self):
        self.source()
        self.write("data/shops.ini", "Version = 1\n2.name = Potions\n2.trade = 2,10,5\n3.name = Smith\n"
                                     "3.trade = 7,1,1\n1.name = Rat shop\n1.trade = 9,9,9\n")
        self.write("config/misc.ini", "MaxShopBuy = 4\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        shops = self.shops()
        self.assertEqual(shops[2].name, b"Potions")  # NPC 2 has vendor 3
        self.assertEqual(shops[4].name, b"Smith")  # NPC 3 has vendor 5
        self.assertEqual(shops[2].trades[0].max_amount, 4)
        assigned = self.issues(report, "vendor_id_assigned")  # NPC 1 (vendor 0) gets a vendor of its own
        self.assertEqual([(i["npc"], i["vendor"]) for i in assigned], [(1, 6)])
        self.assertEqual(shops[5].name, b"Rat shop")
        enf = pubs.read_source(pubs.KINDS["enf"], os.path.join(self.to, "pub", "dtn001.enf"))
        self.assertEqual(enf.field(0, pubs.ENF_VENDOR), 6)  # in the converted ENF too

    def test_a_last_shop_the_loader_would_not_read(self):
        # Found by the mutation run: a last shop with no name and no trades is 9 bytes, which the loader never reads.
        self.source()
        self.write("data/shops.ini", "Version = 2\n3.name = Potions\n3.trade = 2,10,5\n5.name =\n")
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual([s.vendor for s in self.shops()], [1, 2, 3])

    def test_a_list_that_is_not_whole(self):
        self.source()
        self.write("data/shops.ini", "Version = 2\n3.name = Broken\n3.trade = 2,100\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(self.shops()[2].trades, [])
        self.assertTrue(any("not whole" in i["detail"] for i in self.issues(report, "defaulted")))


class DropTest(Folder):
    def drops(self):
        return serverpubs.read_drops(self.read("pub/dtd001.edf"))

    def test_mode_3_odds(self):
        self.source()
        self.write("data/drops.ini", "1 = 2,3,4,0.5, 1,1,10,50\n8 = 5,1,1,60, 6,1,1,60, 7,1,1,0.0001\n"
                                     "2 = 1,1,1,33.3333\n")
        code, report, _ = self.run_import("--accept-loss")
        drops = self.drops()
        self.assertEqual([d.rate for d in drops[1]], [320, 32000])  # under 100%: x 640, nothing else drops
        self.assertEqual(sum(d.rate for d in drops[8]), 64000)  # over 100%: scaled, still one roll
        self.assertEqual([d.rate for d in drops[8]][:2], [32000, 31999])  # the minimum of 1 comes off a tie
        self.assertEqual(drops[8][2].rate, 1)  # a chance stays a chance
        self.assertEqual(drops[2][0].rate, 21333)
        changed = self.issues(report, "drop_odds_changed")
        self.assertEqual([(i["key"], i["value"]) for i in changed], [("8", 0.0001)])  # 1 in 64,000 is 10x that

    def test_modes_1_and_2_change_the_odds(self):
        self.source()
        self.write("config/misc.ini", "DropRateMode = 1\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(len(self.issues(report, "drop_odds_changed")), 1)
        changed = self.issues(report, "drop_odds_changed")[0]
        self.assertEqual(changed["key"], "DropRateMode")
        self.assertIn("EOSERV rolled each drop separately", changed["detail"])
        self.assertIn("at most one drop per kill", changed["detail"])
        drops = serverpubs.read_drops(self.read("pub/dtd001.edf"))
        self.assertEqual([d.rate for d in drops[1]], [318, 63682])  # 0.5% and 100%: over 100%, scaled to one roll


class HomeTest(Folder):
    def inns(self):
        return serverpubs.read_inns(self.read("pub/din001.eid"))

    def world_map(self):
        return json.loads(self.read("import/world-map.json"))

    def test_inns_by_vendor_and_the_level_tiers(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        inns = self.inns()
        self.assertEqual(self.world_map()["homes"], {"newbland": 0, "aeven": 2, "camp": 3})
        self.assertEqual((inns[0].name, inns[0].spawn, inns[0].alternate_level, inns[0].alternate),
                         (b"Wanderer", (1, 3, 4), 10, (2, 5, 6)))  # level.0, then level.10 from level 10 on
        self.assertEqual(inns[0].questions[0], b"Is this the start?")
        self.assertEqual((inns[1].name, inns[1].spawn), (b"", (1, 3, 4)))  # no inn for vendor 2
        self.assertEqual((inns[2].vendor, inns[2].name, inns[2].answers), (3, b"Aeven", [b"A1", b"A2", b"A3"]))
        self.assertEqual(inns[3].name, b"Camp")
        lost = self.issues(report, "level_tiers_not_carried")
        self.assertEqual(lost[0]["lost"], ["level.20 = camp"])

    def test_conflicts(self):
        self.source()
        self.write("data/home.ini", "Version = 2\nhome.location = 1,1,1\nhome.innkeeper = 3\na.location = 2,2,2\n"
                                    "a.innkeeper = 3\nb.location = 3,3,3\nb.innkeeper = 1\nlevel.0 = home\n")
        code, report, _ = self.run_import("--accept-loss")
        conflicts = self.issues(report, "inn_index_conflict")
        self.assertEqual([i["key"] for i in conflicts], ["a.innkeeper", "b.innkeeper"])
        homes = self.world_map()["homes"]
        self.assertEqual(homes["home"], 2)  # the default home's citizens: its inn, vendor 3
        self.assertGreater(homes["a"], 2)
        inns = self.inns()
        self.assertEqual(inns[0].spawn, (1, 1, 1))  # the default spawn: a copy of the default home's

    def test_version_1_innkeeper_with_vendor_0(self):
        self.source()
        self.write("data/home.ini", "Version = 1\nlost.location = 2,9,9\nlost.innkeeper = 7\nlevel.0 = lost\n")
        code, report, _ = self.run_import("--accept-loss")
        assigned = self.issues(report, "vendor_id_assigned")
        self.assertEqual([(i["npc"], i["vendor"]) for i in assigned], [(7, 4)])  # past the inns' vendors 3 and 1
        self.assertEqual(self.world_map()["homes"], {"lost": 3})
        self.assertEqual(self.inns()[3].spawn, (2, 9, 9))

    def test_etheos_sleep_and_race_spawns(self):
        self.source("etheos")
        code, report, _ = self.run_import("--accept-loss", kind="etheos")
        self.assertEqual(code, 0)
        self.assertEqual(report["source"]["schema"], "etheos-0.7")
        self.assertEqual(self.inns()[2].sleep, (2, 7, 7))
        self.assertEqual(self.issues(report, "race_spawns_not_carried")[0]["lost"], ["race.0 = aeven"])


class NewsAndConfigTest(Folder):
    def test_news_and_the_welcome_message(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(self.read("config/news.ini"), b"First news\r\n  \r\n # not a comment\r\nSecond news\r\n")
        proposed = self.read("import/server.ini.proposed").decode("latin-1")
        self.assertIn("joinmessage=Welcome to the source server!\r\n", proposed)
        self.assertIn("maxplayers=175\r\n", proposed)  # config_local overrides config
        self.assertIn("startmap=2\r\n", proposed)
        self.assertIn("servername=Base Server", self.read("config/server.ini").decode())  # not written without the flag

    def test_write_config(self):
        self.source()
        world.write_text(os.path.join(self.base, "config", "server.ini"),
                         "ServerName=Base\r\nPORT = 8090\r\nport=1\r\nother=keep\r\n")
        code, report, _ = self.run_import("--accept-loss", "--write-config")
        lines = self.read("config/server.ini").decode("latin-1").split("\r\n")
        self.assertEqual(lines[:4], ["ServerName=Base", "port=8079", "port=1", "other=keep"])
        self.assertIn("maxplayers=175", lines)
        self.assertIn("joinmessage=Welcome to the source server!", lines)


class VerifyTest(Folder):
    def test_verify_finds_a_changed_byte(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual(run_tool("verify", "--server", self.to)[0], 0)
        path = os.path.join(self.to, "pub", "dat002.eif")
        with open(path, "r+b") as handle:  # the first record's name length: 200 more bytes than there are
            handle.seek(10)
            handle.write(bytes([201]))
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"dat002.eif: record [0-9]+ runs past the end of the file")

    def test_verify_finds_a_server_pub_the_loader_reads_differently(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        path = os.path.join(self.to, "pub", "din001.eid")
        with open(path, "ab") as handle:
            handle.write(b"trailing bytes beyond the last inn")
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertIn("din001.eid", out)


class MutationTest(Folder):
    """Seeded corruption of the source (10.4): a clean exit code and a report, never a crash or a partial write."""

    def test_corrupted_sources(self):
        rng = random.Random(1300)
        self.source()
        pristine = os.path.join(self.tmp, "pristine")
        shutil.copytree(self.src, pristine)
        targets = ["data/pub/dat001.eif", "data/pub/dtn001.enf", "data/pub/dsl001.esf", "data/pub/dat001.ecf",
                   "data/shops.ini", "data/skills.ini", "data/drops.ini", "data/home.ini", "data/news.txt",
                   "config.ini"]
        for run in range(60):
            shutil.rmtree(self.src)
            shutil.copytree(pristine, self.src)
            rel = rng.choice(targets)
            path = os.path.join(self.src, rel)
            with open(path, "rb") as handle:
                data = bytearray(handle.read())
            how = rng.choice(("truncate", "flip", "garbage"))
            if how == "truncate" and data:
                data = data[:rng.randrange(len(data))]
            elif how == "flip" and data:
                for _ in range(rng.randint(1, 8)):
                    data[rng.randrange(len(data))] = rng.randrange(256)
            else:
                data += bytes(rng.randrange(256) for _ in range(rng.randint(1, 64)))
            with open(path, "wb") as handle:
                handle.write(data)
            if os.path.exists(self.to):
                shutil.rmtree(self.to)
            try:
                code, report, err = self.run_import("--accept-loss")
            except Exception as error:  # noqa: BLE001
                self.fail(f"run {run} ({how} {rel}) crashed: {error!r}")
            self.assertIn(code, (0, 1, 3, 5), f"run {run} ({how} {rel})")
            if code != 0:
                self.assertFalse(os.path.exists(self.to), f"run {run} ({how} {rel}): exit {code}, then {err}")
            else:
                self.assertEqual(verity_worldtool.verify_folder(self.to), [], f"run {run} ({how} {rel})")


if __name__ == "__main__":
    unittest.main()
