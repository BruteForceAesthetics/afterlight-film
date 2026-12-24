"""Optional real Blender integration. Opt in only on AC after reviewing the workload."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/"skills"/"afterlight-film"
sys.path.insert(0,str(SKILL/"scripts"))
from common import read, save, load_plan, shot_folder
from afterlight import cli, run


@unittest.skipUnless(os.environ.get("AF_TEST_BLENDER")=="1","Optional Blender integration not enabled")
class BlenderTest(unittest.TestCase):
    def test_evaluated_rig_and_original_geometry(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            src, work = Path(tmp)/"src",Path(tmp)/"work"
            src.mkdir()
            Image.new("RGB",(96,128),"#4b6050").save(src/"reference.png")
            def task(name,*args):
                return run(cli().parse_args([name,"-w",str(work),*args]))
            budget = task("doctor")
            self.assertNotEqual(budget["ceiling"]["level"],"boards",budget)
            task("scan",str(src))
            story = read(work/"story.json")
            ident = next(iter(story["notes"]))
            story["notes"][ident]["visible"] = "Muted swatch for a synthetic test"
            doc = (SKILL/"references"/"modeling.md").read_text(encoding="utf8")
            design = json.loads(doc.split("```json")[1].split("```")[0])
            design["nodes"].extend([
                dict(name="Block",shape="box",mat="body",size=[.04,.03,.02],at=[0,.07,.01]),
                dict(name="Duplicate",shape="box",mat="body",size=[.04,.03,.02],at=[0,.07,.01]),
                dict(name="Shoulder",shape="group",at=[0,0,0]),
                dict(name="Wrist",shape="group",at=[.3,.1,.32]),
                dict(name="Pole",shape="group",at=[0,0,0])])
            story["beats"] = [dict(photo=ident, kind="cg",action="Move dial", seconds=.25,
                                   design=design,check="Look for duplicate fixture and roughness deviation")]
            save(work/"story.json",story)
            task("plan")
            row = load_plan(work)["shots"][0]
            folder = shot_folder(work,row)
            task("scene","S001")
            (folder/"scene.blend").rename(folder/"base.blend")
            save(folder/"acting.json",dict(
                tracks=[dict(object="Dial",channel="local_degrees",keys=[[1,90,0,0],[6,90,0,15]]),
                        dict(object="Wrist",channel="local_location",keys=[[1,.3,.1,.32],[6,.32,.12,.3]])],
                reaches=[dict(shoulder="Shoulder",wrist="Wrist",pole="Pole",upper=.3,forearm=.26,
                              first=1,last=6,direction=[0,-1,0],offset=0)]))
            task("perform","S001")
            save(folder/"contacts.json",dict(
                contacts=[
                    dict(name="Elbow",type="bend",points=["Shoulder","Pole","Wrist"],first=1,last=6,
                         forward=[0,-1,0],min_forward_mm=20),
                    dict(name="Arm",type="span",points=["Shoulder","Pole"],first=1,last=6,
                         min_mm=299.95,max_mm=300.05),
                    dict(name="Wrong direction",type="bend",points=["Shoulder","Pole","Wrist"],
                         first=1,last=6,forward=[0,1,0],min_forward_mm=1)],
                surfaces=[dict(object="Block",frames=[1],ranges={"Roughness":[.76,.86]})]))
            task("continuity","S001")
            flags = read(folder/"continuity.json")["flags"]
            self.assertEqual(sum(f["name"]=="Wrong direction" for f in flags),6)
            self.assertFalse(any(f["name"] in ("Arm","Elbow") for f in flags))
            check = next(f for f in flags if f["name"]=="Block")["reasons"]
            self.assertIn("Roughness outside approved range",check)
            self.assertIn("coincident geometry Duplicate",check)
            # The intentionally bad shot is never presented as a finished film.
            with self.assertRaisesRegex(ValueError,"measured pilot"):
                task("render","S001","--minutes","1")


if __name__=="__main__":
    unittest.main()
