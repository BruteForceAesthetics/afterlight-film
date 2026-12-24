"""Offline tests. Only tiny in-memory fixtures and temporary project folders."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

CODE = Path(__file__).resolve().parents[1]/"skills"/"afterlight-film"/"scripts"
sys.path.insert(0, str(CODE))
import album
import capacity
from common import read, save, photo, load_plan, inside, shot_folder
from performance import elbow, knots
import story
import edit
from afterlight import cli, run


class CapacityTests(unittest.TestCase):
    def setUp(self):
        self.hw = dict(ram=32,available=15,threads=12,ac=True,disk=43,
                       gpus=[dict(name="Fixture",total=12,free=10)])
    def test_power_and_capacity(self):
        self.assertEqual(capacity.choose(self.hw)["level"],"cinema")
        for patch in (dict(ac=None),dict(ac=False),dict(ram=8),dict(available=3),dict(disk=4),
                      dict(threads=2),dict(tools={"blender":None})):
            self.assertEqual(capacity.choose(self.hw|patch,"cinema")["level"],"boards")
        for patch in (dict(gpus=[]),dict(gpus=self.hw["gpus"]*2),dict(gpus=[dict(total=12,free=2)])):
            self.assertEqual(capacity.choose(self.hw|patch)["backend"],"CPU")
        self.assertEqual(capacity.choose(self.hw,"proof")["width"],640)
        self.assertEqual(capacity.choose(self.hw|dict(available=10))["width"],1280)

    def test_budget(self):
        cfg = capacity.choose(self.hw)
        self.assertLess(capacity.allowance(self.hw,cfg,20,.5,1),60)
        for args in ((1000,10,1),(60000,1,1400),(20,.1,float("nan")),(1,0,10)):
            with self.assertRaises(ValueError):
                capacity.allowance(self.hw,cfg,*args)


class MotionTests(unittest.TestCase):
    def test_length_and_direction(self):
        import math
        a,b = (0,0,0),(.24,.08,.32)
        for sign in (-1,1):
            c = elbow(a,b,.312,.27,(0,sign,0))
            self.assertAlmostEqual(math.dist(a,c),.312)
            self.assertAlmostEqual(math.dist(c,b),.27)
            self.assertGreater(c[1]*sign,0)
        for b in ((0,0,0),(1,2,3),(.3,0,0)):
            with self.assertRaises(ValueError):
                elbow(a,b,.312,.27,(1,0,0))

    def test_hold_and_limits(self):
        samples = dict(knots([[1,0],[4,.24],[12,.24],[18,0]],18,1))
        self.assertEqual(len(samples),18)
        self.assertTrue(all(0<=s[0]<=.24 for s in samples.values()))
        self.assertEqual(samples[9],(.24,))
        with self.assertRaises(ValueError):
            list(knots([[1,0],[1,.9]],5,1))


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.src = self.base/"来源 photos"
        self.src.mkdir()
        self.work = self.base/"work space"
        self.work.mkdir()
        Image,_,_ = album.image_tools()
        for k,(w,h,c) in enumerate([(96,144,"#102334"),(128,72,"#aa8877"),(72,72,"#6f7855")]):
            img = Image.new("RGB",(w,h),c)
            exif = Image.Exif()
            if k==0:
                exif[274] = 6
                exif[270] = "unused personal tag"
            img.save(self.src/f"shot{k}.jpg",exif=exif)
        shutil.copyfile(self.src/"shot0.jpg",self.src/"shot4.jpg")
        (self.src/"bad.jpg").write_bytes(b"bad input")
        self.scan = album.scan(self.work,self.src)
        self.data = read(self.work/"catalog.json")
        self.ids = [r["id"] for r in self.data["items"]]

    def direct(self):
        s = read(self.work/"story.json")
        s["title"] = "</script><script>bad()</script>"
        for j,i in enumerate(self.ids):
            s["notes"][i].update(visible="visible"+str(j),motif="curve",light="rim")
        s["beats"] = [dict(photo=i,kind="photo",seconds=k+1,action="=x",role="beat",check="check")
                      for k,i in enumerate(self.ids)]
        s["beats"][0]["with"] = self.ids[1:]
        s["pins"] = {"S002":.875}
        save(self.work/"story.json",s)
        return s

    def test_ingest_and_privacy(self):
        self.assertEqual(self.scan["kept"],3)
        self.assertEqual(len(self.scan["skipped"]),1)
        self.assertEqual(self.scan["exact_duplicates"],1)
        self.assertEqual(self.scan["undated"],3)
        Image,_,_ = album.image_tools()
        with Image.open(photo(self.work,self.ids[0])) as im:
            self.assertEqual(im.size,(144,96))
            self.assertFalse(im.getexif())
        self.assertNotIn("shot0",json.dumps(self.data))
        self.assertNotIn("personal tag",str(self.data))
        self.assertTrue((self.work/self.scan["sheets"][0]).is_file())
        with self.assertRaises(ValueError):
            inside(self.work,"../source")

    def test_replanning_and_pins(self):
        rough = story.plan(self.work)
        self.assertEqual(rough["mode"],"rough")
        s = self.direct()
        story.plan(self.work,24,3.29)
        plan = load_plan(self.work)
        self.assertEqual([0,21],[x["start"] for x in plan["shots"][:2]])
        self.assertEqual(plan["frames"],79)
        self.assertNotIn("<script>bad()", (self.work/"board.html").read_text(encoding="utf8"))
        self.assertIn("'=x",(self.work/"edit.csv").read_text(encoding="utf-8-sig"))
        s["beats"][1]["action"] = "another"
        save(self.work/"story.json",s)
        with self.assertRaises(ValueError):
            load_plan(self.work)
        story.plan(self.work,24,3.29)
        new = load_plan(self.work)
        self.assertNotEqual(new["shots"][1]["take"],plan["shots"][1]["take"])
        self.assertEqual(new["shots"][0]["take"],plan["shots"][0]["take"])
        with self.assertRaises(ValueError):
            story.plan(self.work,24,.5)
        s["notes"][self.ids[0]]["exclude"] = True
        save(self.work/"story.json",s)
        with self.assertRaises(ValueError):
            story.plan(self.work)

    def test_new_photos(self):
        s = self.direct()
        self.src.joinpath("shot1.jpg").unlink()
        second = album.scan(self.work,self.src)
        self.assertEqual(second["stale_beats"],[self.ids[1]])
        self.assertEqual(read(self.work/"story.json")["notes"][self.ids[0]],s["notes"][self.ids[0]])
        with self.assertRaises(ValueError):
            story.plan(self.work)

    def test_output_is_not_source(self):
        nested = self.src/"accident"
        with self.assertRaises(ValueError):
            run(cli().parse_args(["scan","-w",str(nested),str(self.src)]))
        self.assertFalse(nested.exists())

    def test_rough_and_missing_cg_not_deliverable(self):
        story.plan(self.work)
        args = cli().parse_args(["cut","-w",str(self.work),"--width","640"])
        with self.assertRaisesRegex(ValueError,"directed"):
            edit.assemble(self.work,args)
        s = self.direct()
        s["beats"][1]["kind"]="cg"
        save(self.work/"story.json",s)
        story.plan(self.work)
        with self.assertRaisesRegex(ValueError,"incomplete"):
            edit.assemble(self.work,args)

    @unittest.skipUnless(capacity.tool("ffmpeg",False) and capacity.tool("ffprobe",False), "Set FFMPEG and FFPROBE")
    def test_conform(self):
        s = self.direct()
        for rate in (24,25,30):
            story.plan(self.work,rate,3.29)
            args = cli().parse_args(["cut","-w",str(self.work),"--width","640"])
            data = edit.assemble(self.work,args)
            self.assertFalse(data["audio"])
            self.assertTrue(edit.assemble(self.work,args)["cached"])
            audit_args = cli().parse_args(["audit","-w",str(self.work)])
            result = edit.audit(self.work,audit_args)
            self.assertEqual(result["decoded"], round(rate*3.29))
            self.assertNotIn("</script><script>bad()", (Path(result["folder"])/"review.html").read_text(encoding="utf8"))
            self.assertEqual(len(edit.probe(data["file"])["streams"]),1)


if __name__ == "__main__":
    unittest.main()
