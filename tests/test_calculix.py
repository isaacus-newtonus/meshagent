"""Regression checks for the CalculiX static benchmark adapter."""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.physics.calculix import (
    find_ccx, parse_dat, solve_static, validate_solver_log,
    validate_static_input, write_static_input,
)

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "artifacts/phase8/v1"
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class CalculiXUnitTests(unittest.TestCase):
    def test_dat_parser_reads_all_tables(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.dat"
            path.write_text(
                " displacements (vx,vy,vz) for set NALL and time 1.0\n"
                " 1 1.0E-3 2.0E-3 3.0E-3\n"
                " forces (fx,fy,fz) for set SUPPORT and time 1.0\n"
                " 1 -1.0E+03 0.0 0.0\n"
                " stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set EALL and time 1.0\n"
                " 1 1 1.0E+01 2.0 3.0 4.0 5.0 6.0\n",
                encoding="utf-8",
            )
            tables = parse_dat(path)
            self.assertEqual(tables["displacements"][1].tolist(), [0.001, 0.002, 0.003])
            self.assertEqual(tables["forces"][1].tolist(), [-1000.0, 0.0, 0.0])
            self.assertEqual(tables["stresses"][1][0].tolist(), [10.0, 2.0, 3.0, 4.0, 5.0, 6.0])

    def test_dat_parser_rejects_missing_tables(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.dat"
            path.write_text("no result tables\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no displacement table"):
                parse_dat(path)

    def test_input_wraps_node_sets_and_uses_c3d4(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            metadata = write_static_input(ARCHIVE / "bar/coarse.msh", path, 0.0)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertIn("*ELEMENT, TYPE=C3D4, ELSET=EALL", lines)
            self.assertAlmostEqual(metadata["applied_force_n"], 1440.0)
            in_set = False
            for line in lines:
                if line.startswith("*NSET"):
                    in_set = True
                    continue
                if line.startswith("*"):
                    in_set = False
                if in_set:
                    self.assertLessEqual(len(line.split(",")), 16)

    def test_input_validation_rejects_unit_error(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            write_static_input(ARCHIVE / "bar/coarse.msh", path, 0.0)
            lines = path.read_text(encoding="utf-8").splitlines()
            index = lines.index("*ELASTIC")
            lines[index + 1] = "210000000, 0.3"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unit/material mismatch"):
                validate_static_input(path, 0.0)

    def test_input_validation_rejects_empty_group_and_underconstraint(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            write_static_input(ARCHIVE / "bar/coarse.msh", path, 0.0)
            original = path.read_text(encoding="utf-8")
            empty = original
            start = empty.index("*NSET, NSET=LOAD_END")
            end = empty.index("*", start + 1)
            empty = empty[:start] + "*NSET, NSET=LOAD_END\n" + empty[end:]
            path.write_text(empty, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Empty CalculiX node set"):
                validate_static_input(path, 0.0)
            path.write_text(original.replace("Z_MIN, 3, 3\n", ""), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "underconstraint"):
                validate_static_input(path, 0.0)

    def test_solver_log_validation_rejects_warning(self):
        with self.assertRaisesRegex(ValueError, "solver warning/error"):
            validate_solver_log("*WARNING injected test warning\nJob finished\n")

    def test_swapped_load_and_support_are_rejected(self):
        with TemporaryDirectory() as directory:
            source = ARCHIVE / "bar/coarse.msh"
            modified = Path(directory) / "swapped.msh"
            names = {b'"fixed_end"': b'"load_end"', b'"load_end"': b'"fixed_end"'}
            original = source.read_bytes()
            payload, count = re.subn(rb'"(?:fixed_end|load_end)"', lambda m: names[m[0]], original)
            self.assertEqual(count, 2)
            modified.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, "Mesh group on the wrong geometry: fixed_end"):
                write_static_input(modified, Path(directory) / "job.inp", 0.0)


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class CalculiXIntegrationTests(unittest.TestCase):
    def test_bar_matches_analytic_solution_and_scikit_fem(self):
        report = json.loads((ARCHIVE / "report.json").read_text(encoding="utf-8"))
        expected = report["cases"]["bar"]["levels"]["coarse"]
        with TemporaryDirectory() as directory:
            result, _, stdout = solve_static(
                ARCHIVE / "bar/coarse.msh", 0.0, Path(directory), executable=CCX,
            )
        self.assertIn("Job finished", stdout)
        self.assertLess(result["relative_analytic_error"], 1e-6)
        self.assertLess(result["relative_force_residual"], 1e-6)
        self.assertLess(abs(result["end_mean_ux_mm"] - expected["end_mean_ux_mm"]) /
                        abs(expected["end_mean_ux_mm"]), 1e-6)

    def test_plate_matches_scikit_fem_displacement_and_stress(self):
        report = json.loads((ARCHIVE / "report.json").read_text(encoding="utf-8"))
        expected = report["cases"]["plate-r4"]["levels"]["coarse"]
        with TemporaryDirectory() as directory:
            result, _, _ = solve_static(
                ARCHIVE / "plate-r4/coarse.msh", 4.0, Path(directory), executable=CCX,
            )
        for field in ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"):
            self.assertLess(abs(result[field] - expected[field]) / abs(expected[field]), 1e-6)
        self.assertLess(
            abs(result["annulus_integrated_volume_mm3"] - expected["annulus_integrated_volume_mm3"])
            / expected["annulus_integrated_volume_mm3"],
            1e-6,
        )


if __name__ == "__main__":
    unittest.main()
