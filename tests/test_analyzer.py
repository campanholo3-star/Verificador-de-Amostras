import os
from pathlib import Path
import tempfile
import unittest

from sample_monitor.analyzer import AnalysisConfig, analyze_folder
from sample_monitor.sequence import parse_sequence_spec


def _touch_with_order(folder: Path, filename: str, timestamp_sec: float) -> Path:
    path = folder / filename
    path.write_text("Wavelength,Absorbance\n900,0.5\n", encoding="utf-8")
    os.utime(path, (timestamp_sec, timestamp_sec))
    return path


class AnalyzerTests(unittest.TestCase):
    def test_valid_sequence_six_files_per_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for s in (1, 2):
                for sensor in range(1, 7):
                    _touch_with_order(folder, f"{s:03d}_Leite_S{sensor}.csv", t)
                    t += 2.0
            # Amostra 3 ainda em andamento (3 de 6 arquivos)
            for sensor in range(1, 4):
                _touch_with_order(folder, f"003_Leite_S{sensor}.xlsx", t)
                t += 2.0

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("001"),
                min_files_per_sample=6,
                max_files_per_sample=6,
            )
            res = analyze_folder(folder, cfg)
            self.assertFalse(res.has_error)
            self.assertEqual(res.current_sample, "003")
            self.assertEqual(res.previous_sample, "002")
            self.assertEqual(res.current_file_count, 3)
            self.assertEqual(res.total_samples, 3)

    def test_detects_combine_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for sensor in range(1, 7):
                _touch_with_order(folder, f"001_Soja_S{sensor}.xlsx", t)
                t += 1.0
            _touch_with_order(folder, "combine.xlsx", t + 1.0)

            cfg = AnalysisConfig(spec=parse_sequence_spec("001"))
            res = analyze_folder(folder, cfg)
            self.assertTrue(res.has_error)
            self.assertEqual(res.extra_flagged_files, ("combine.xlsx",))
            self.assertTrue(any(a.kind == "combine" for a in res.alerts))

    def test_detects_repetition_excess_and_out_of_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for sensor in range(1, 8):  # 7 arquivos quando o sensor espera 6
                _touch_with_order(folder, f"001_Silagem_S{sensor}.csv", t)
                t += 1.0
            for sensor in range(1, 7):
                _touch_with_order(folder, f"002_Silagem_S{sensor}.csv", t)
                t += 1.0
            # Reaparição tardia da amostra 001 após 002
            _touch_with_order(folder, "001_Silagem_S8.csv", t + 5.0)

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("001"),
                min_files_per_sample=6,
                max_files_per_sample=6,
            )
            res = analyze_folder(folder, cfg)
            self.assertTrue(res.has_error)
            rep_alerts = [a for a in res.alerts if a.kind == "repetition"]
            self.assertGreaterEqual(len(rep_alerts), 2)

    def test_detects_sequence_break_and_incomplete_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            # 001 com apenas 4 arquivos
            for sensor in range(1, 5):
                _touch_with_order(folder, f"001_Leite_S{sensor}.csv", t)
                t += 1.0
            # Pulou 002 e foi para 003
            for sensor in range(1, 7):
                _touch_with_order(folder, f"003_Leite_S{sensor}.csv", t)
                t += 1.0

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("001"),
                min_files_per_sample=6,
                max_files_per_sample=7,
            )
            res = analyze_folder(folder, cfg)
            self.assertTrue(res.has_error)
            kinds = {a.kind for a in res.alerts}
            self.assertIn("incomplete", kinds)
            self.assertIn("sequence_break", kinds)

    def test_batch_start_ignores_prior_samples_and_other_prefixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            # Lote anterior (001..002) e outro produto (Soja)
            for s in (1, 2):
                for sensor in range(1, 7):
                    _touch_with_order(folder, f"Leite_{s:03d}_S{sensor}.csv", t)
                    t += 1.0
            _touch_with_order(folder, "Soja_050_S1.csv", t)
            t += 1.0
            # Lote atual começa em Leite_050
            for sensor in range(1, 8):  # 7 arquivos (permitido em 6-7)
                _touch_with_order(folder, f"Leite_050_S{sensor}.csv", t)
                t += 1.0

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("Leite_050"),
                min_files_per_sample=6,
                max_files_per_sample=7,
                filter_from_batch_start=True,
            )
            res = analyze_folder(folder, cfg)
            self.assertFalse(res.has_error)
            self.assertEqual(res.current_sample, "Leite_050")
            self.assertEqual(res.previous_sample, "-")
            self.assertEqual(res.ignored_prior_files, 13)

    def test_ignores_excel_temp_lock_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for sensor in range(1, 7):
                _touch_with_order(folder, f"001_S{sensor}.xlsx", t)
                t += 1.0
            _touch_with_order(folder, "~$001_S1.xlsx", t)

            cfg = AnalysisConfig(spec=parse_sequence_spec("001"))
            res = analyze_folder(folder, cfg)
            self.assertFalse(res.has_error)
            self.assertEqual(res.total_sample_files, 6)

    def test_inno_seven_files_csv_dat_and_average_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for sample in (1000, 1001, 1002):
                for r in range(1, 4):
                    _touch_with_order(folder, f"{sample}_Column MR2 - leite_20261201_15272{r}.csv", t)
                    t += 0.5
                    _touch_with_order(folder, f"{sample}_Column MR2 - leite_20261201_15272{r}.dat", t)
                    t += 0.5
                _touch_with_order(folder, f"{sample}_Column MR2 - leite_average_20261201_152729.csv", t)
                t += 2.0

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("1000", batch_prefix="leite", end_text="1002"),
                min_files_per_sample=7,
                max_files_per_sample=7,
                check_batch_end=True,
            )
            res = analyze_folder(folder, cfg)
            self.assertFalse(res.has_error)
            self.assertEqual(res.current_sample, "1002")
            self.assertEqual(res.previous_sample, "1001")
            self.assertEqual(res.current_file_count, 7)
            self.assertEqual(res.total_samples, 3)
            self.assertEqual(res.total_sample_files, 21)

    def test_combined_count_and_batch_end_audit_missing_tail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            for r in range(1, 4):
                _touch_with_order(folder, f"1000_Column MR2 - leite_20261201_15272{r}.csv", t)
                _touch_with_order(folder, f"1000_Column MR2 - leite_20261201_15272{r}.dat", t + 0.1)
                t += 1.0
            _touch_with_order(folder, "1000_Column MR2 - leite_average_20261201_152729.csv", t)
            # Dois arquivos combined extras
            _touch_with_order(folder, "1000_Column MR2 - leite_combined_20261201_152730.csv", t + 1.0)
            _touch_with_order(folder, "1001_Column MR2 - leite_combined_20261201_152830.csv", t + 2.0)

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("1000", end_text="1002"),
                min_files_per_sample=7,
                max_files_per_sample=7,
                check_batch_end=True,
            )
            res = analyze_folder(folder, cfg)
            self.assertTrue(res.has_error)
            self.assertEqual(len(res.extra_flagged_files), 2)
            self.assertTrue(any("1001, 1002" in a.detail for a in res.alerts))

    def test_config_texas_resolves_six_files(self) -> None:
        from sample_monitor.config import AppSettings

        settings = AppSettings(files_per_sample_mode="texas")
        self.assertEqual(settings.resolve_file_bounds(), (6, 6))
        settings_inno = AppSettings(files_per_sample_mode="inno")
        self.assertEqual(settings_inno.resolve_file_bounds(), (7, 7))
        self.assertEqual(AppSettings(extra_keywords="").resolve_extra_keywords(), ("combine",))

    def test_verify_now_audit_tolerates_copied_file_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            # Simula pasta copiada onde 1002 tem mtime anterior a 1001
            for r in range(1, 4):
                _touch_with_order(folder, f"1002_S{r}.csv", 1_700_000_001.0)
                _touch_with_order(folder, f"1002_S{r}.dat", 1_700_000_001.0)
            _touch_with_order(folder, "1002_average.csv", 1_700_000_001.0)

            for r in range(1, 4):
                _touch_with_order(folder, f"1000_S{r}.csv", 1_700_000_005.0)
                _touch_with_order(folder, f"1000_S{r}.dat", 1_700_000_005.0)
            _touch_with_order(folder, "1000_average.csv", 1_700_000_005.0)

            for r in range(1, 4):
                _touch_with_order(folder, f"1001_S{r}.csv", 1_700_000_010.0)
                _touch_with_order(folder, f"1001_S{r}.dat", 1_700_000_010.0)
            _touch_with_order(folder, "1001_average.csv", 1_700_000_010.0)

            cfg = AnalysisConfig(
                spec=parse_sequence_spec("1000", end_text="1002"),
                min_files_per_sample=7,
                max_files_per_sample=7,
                check_batch_end=True,
            )
            res = analyze_folder(folder, cfg)
            self.assertFalse(res.has_error)
            self.assertEqual(res.previous_sample, "1001")
            self.assertEqual(res.current_sample, "1002")
            self.assertEqual(len(res.all_seen_filenames), 21)

    def test_incompatible_prefix_range_raises_error(self) -> None:
        with self.assertRaises(ValueError):
            parse_sequence_spec("1000", end_text="AN005")
        spec_an = parse_sequence_spec("AN001", end_text="AN005")
        self.assertEqual(spec_an.end_index, 5)

    def test_corrected_baseline_heals_out_of_order_and_continues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            t = 1_700_000_000.0
            # Ordem cronológica: 1000, 1001, 1003 (pulou), depois 1002
            for sample in (1000, 1001, 1003, 1002):
                for r in range(1, 4):
                    _touch_with_order(folder, f"{sample}_S{r}.csv", t)
                    t += 0.5
                    _touch_with_order(folder, f"{sample}_S{r}.dat", t)
                    t += 0.5
                _touch_with_order(folder, f"{sample}_average.csv", t)
                t += 1.0

            spec = parse_sequence_spec("1000")
            # Antes de corrigir: acusa ordem trocada
            res_before = analyze_folder(folder, AnalysisConfig(spec=spec, min_files_per_sample=7, max_files_per_sample=7))
            self.assertTrue(res_before.has_error)
            self.assertTrue(any(a.kind == "sequence_break" for a in res_before.alerts))

            # Após clicar Corrigir: consolida 1000..1003 pela ordem do nome
            corrected_set = res_before.all_seen_filenames
            res_fixed = analyze_folder(
                folder,
                AnalysisConfig(
                    spec=spec,
                    min_files_per_sample=7,
                    max_files_per_sample=7,
                    corrected_filenames=corrected_set,
                ),
            )
            self.assertFalse(res_fixed.has_error)
            self.assertEqual(res_fixed.previous_sample, "1002")
            self.assertEqual(res_fixed.current_sample, "1003")
            self.assertEqual(res_fixed.total_samples, 4)

            # Nova amostra 1004 continua normalmente após 1003
            for r in range(1, 4):
                _touch_with_order(folder, f"1004_S{r}.csv", t + r)
                _touch_with_order(folder, f"1004_S{r}.dat", t + r + 0.1)
            _touch_with_order(folder, "1004_average.csv", t + 5.0)

            res_next = analyze_folder(
                folder,
                AnalysisConfig(
                    spec=spec,
                    min_files_per_sample=7,
                    max_files_per_sample=7,
                    corrected_filenames=corrected_set,
                ),
            )
            self.assertFalse(res_next.has_error)
            self.assertEqual(res_next.previous_sample, "1003")
            self.assertEqual(res_next.current_sample, "1004")
            self.assertEqual(res_next.total_samples, 5)


if __name__ == "__main__":
    unittest.main()
