"""Tests for platform/tools/dfm2cpp.py (run: python -I -m unittest discover -s tests/client/tools)."""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "..", "platform", "tools", "dfm2cpp.py")
spec = importlib.util.spec_from_file_location("dfm2cpp", TOOL)
dfm2cpp = importlib.util.module_from_spec(spec)
sys.modules["dfm2cpp"] = dfm2cpp
spec.loader.exec_module(dfm2cpp)

FORM = """object MainForm: TMainForm
  Left = 386
  BorderStyle = bsNone
  Caption = 'Endless Online'
  ClientHeight = 488
  Font.Style = []
  OldCreateOrder = True
  OnCreate = FormCreate
  object Caps1: TDDSCaps
    Caps_ = [ddscaps_primarysurface, ddscaps_videomemory]
    Left = 38
  end
  object Desc1: TDDSurfaceDesc
    Flags_ = [ddsd_caps]
    SCaps = Caps1
  end
  object Buffer1: TDSBufferDesc
    Flags_ = [dsbcaps_getcurrentposition2_]
  end
  object client: TClientSocket
    Active = False
    Port = 8078
    OnRead = clientRead
  end
end
"""


class Dfm2CppTest(unittest.TestCase):
    def generate(self, text):
        return dfm2cpp.generate(dfm2cpp.parse(text), "TMainForm.h")

    def test_components_are_created_in_order_and_owned_by_the_form(self):
        code = self.generate(FORM)
        first = code.index("form.Caps1 = form.InsertComponent(std::make_unique<TDDSCaps>(&form));")
        second = code.index("form.Desc1 = form.InsertComponent(std::make_unique<TDDSurfaceDesc>(&form));")
        self.assertLess(first, second)

    def test_properties_sets_references_and_flags(self):
        code = self.generate(FORM)
        self.assertIn("form.BorderStyle = bsNone;", code)
        self.assertIn('form.Caption = "Endless Online";', code)
        self.assertIn("form.ClientHeight = 488;", code)
        self.assertIn("form.Font->Style = TFontStyles();", code)
        self.assertIn("form.Caps1->Caps = DDSCAPS_PRIMARYSURFACE | DDSCAPS_VIDEOMEMORY;", code)
        self.assertIn("form.Desc1->SCaps = form.Caps1;", code)
        # A trailing underscore only marked a clashing set element name.
        self.assertIn("form.Buffer1->Flags = DSBCAPS_GETCURRENTPOSITION2;", code)
        self.assertIn("form.client->Active = false;", code)
        self.assertIn("form.client->Port = 8078;", code)

    def test_design_only_properties_are_not_emitted(self):
        code = self.generate(FORM)
        self.assertNotIn("Left", code)
        self.assertNotIn("OldCreateOrder", code)

    def test_events_bind_to_form_methods_and_oncreate_runs_last(self):
        code = self.generate(FORM)
        self.assertIn("form.OnCreate = Handler(form, &TMainForm::FormCreate);", code)
        self.assertIn("form.client->OnRead = Handler(form, &TMainForm::clientRead);", code)
        self.assertLess(code.index("*reference = &form;"), code.index("InsertComponent"))
        self.assertLess(code.index("Handler(form, &TMainForm::clientRead)"), code.index("application.FormLoaded(&form);"))

    def test_unknown_property_stops_the_build(self):
        text = FORM.replace("  Port = 8078\n", "  Port = 8078\n  Service = 'x'\n")
        with self.assertRaises(dfm2cpp.DfmError) as caught:
            self.generate(text)
        self.assertIn("client.Service", str(caught.exception))

    def test_reference_to_missing_component_stops_the_build(self):
        with self.assertRaises(dfm2cpp.DfmError):
            self.generate(FORM.replace("SCaps = Caps1", "SCaps = Nowhere"))

    def test_unbalanced_dfm_is_an_error(self):
        with self.assertRaises(dfm2cpp.DfmError):
            dfm2cpp.parse(FORM.rsplit("end", 1)[0])


if __name__ == "__main__":
    unittest.main()
