import unittest

from sample_monitor.sequence import (
    extract_free_sample_id,
    extract_sample_id,
    int_to_letters,
    letters_to_int,
    parse_sequence_spec,
)


class SequenceTests(unittest.TestCase):
    def test_letter_conversion_roundtrip(self) -> None:
        self.assertEqual(letters_to_int("A"), 1)
        self.assertEqual(letters_to_int("Z"), 26)
        self.assertEqual(letters_to_int("AA"), 27)
        self.assertEqual(int_to_letters(1), "A")
        self.assertEqual(int_to_letters(27), "AA")

    def test_parse_numeric_padded_and_unpadded(self) -> None:
        spec_pad = parse_sequence_spec("001")
        self.assertEqual(spec_pad.start_index, 1)
        self.assertEqual(spec_pad.format_index(5), "005")
        self.assertEqual(spec_pad.format_index(234), "234")

        spec_plain = parse_sequence_spec("10")
        self.assertEqual(spec_plain.format_index(10), "10")
        self.assertEqual(spec_plain.format_index(11), "11")

    def test_parse_letters_and_prefix_formats(self) -> None:
        spec_let = parse_sequence_spec("A")
        self.assertEqual(spec_let.format_index(1), "A")
        self.assertEqual(spec_let.format_index(2), "B")

        spec_pref_num = parse_sequence_spec("Leite_001")
        self.assertEqual(spec_pref_num.prefix, "Leite_")
        self.assertEqual(spec_pref_num.format_index(12), "Leite_012")

        spec_pref_let = parse_sequence_spec("Lote_A")
        self.assertEqual(spec_pref_let.prefix, "Lote_")
        self.assertEqual(spec_pref_let.format_index(3), "Lote_C")

    def test_extract_sample_id_modes(self) -> None:
        spec_num = parse_sequence_spec("001")
        res = extract_sample_id("005_Leite_NIR1", spec_num, mode="auto")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.index, 5)
        self.assertEqual(res.display_id, "005")

        # Ignora data YYYYMMDD se houver bloco numérico da amostra
        res_date = extract_sample_id("20260923_012_Soja_S3", spec_num, mode="auto")
        self.assertIsNotNone(res_date)
        assert res_date is not None
        self.assertEqual(res_date.index, 12)

        # Prefixo explícito / lote específico
        spec_leite = parse_sequence_spec("Leite_001")
        res_leite = extract_sample_id("2026_Leite_007_NIR2", spec_leite, mode="auto")
        self.assertIsNotNone(res_leite)
        assert res_leite is not None
        self.assertEqual(res_leite.index, 7)
        self.assertEqual(res_leite.display_id, "Leite_007")

        # Letras curtas mesmo com texto no nome
        spec_alpha = parse_sequence_spec("A")
        res_alpha = extract_sample_id("Soja_C_NIR4", spec_alpha, mode="auto")
        self.assertIsNotNone(res_alpha)
        assert res_alpha is not None
        self.assertEqual(res_alpha.index, 3)
        self.assertEqual(res_alpha.display_id, "C")

        # Bloco específico
        res_blk = extract_sample_id("Lote2_Soja_042_NIR1", spec_num, mode="block_n", block_index=3)
        self.assertIsNotNone(res_blk)
        assert res_blk is not None
        self.assertEqual(res_blk.index, 42)

        # Início numérico 1000 + filtro de texto opcional (ex: leite aparece depois no nome)
        spec_1000_leite = parse_sequence_spec("1000", batch_prefix="leite", end_text="1005")
        self.assertEqual(spec_1000_leite.end_index, 1005)
        res_inno = extract_sample_id("1001_Column MR2 - leite_20261201_152720", spec_1000_leite, mode="auto")
        self.assertIsNotNone(res_inno)
        assert res_inno is not None
        self.assertEqual(res_inno.index, 1001)
        self.assertEqual(res_inno.display_id, "1001")
        self.assertTrue(res_inno.has_batch_prefix)

        with self.assertRaises(ValueError):
            parse_sequence_spec("1005", end_text="1000")

        # Número colado no texto no 1º bloco + timestamp numérico depois (ex: 1296Leite_16scans_113104)
        spec_1296 = parse_sequence_spec("1296")
        res_1296 = extract_sample_id("1296Leite_16scans_113104", spec_1296, mode="auto")
        self.assertIsNotNone(res_1296)
        assert res_1296 is not None
        self.assertEqual(res_1296.index, 1296)
        self.assertEqual(res_1296.display_id, "1296")

    def test_extract_free_sample_id(self) -> None:
        res_num = extract_free_sample_id("1296Leite_16scans_113104", mode="auto")
        self.assertIsNotNone(res_num)
        assert res_num is not None
        self.assertEqual(res_num[0], "1296")
        self.assertTrue(res_num[1])

        res_alpha = extract_free_sample_id("AB12_Leite_S1", mode="auto")
        self.assertIsNotNone(res_alpha)
        assert res_alpha is not None
        self.assertEqual(res_alpha[0], "AB12")
        self.assertTrue(res_alpha[1])

        res_fb = extract_free_sample_id("20261207_SojaA_S1", mode="first_block")
        self.assertIsNotNone(res_fb)
        assert res_fb is not None
        self.assertEqual(res_fb[0], "20261207")
        self.assertTrue(res_fb[1])

        res_pref = extract_free_sample_id("1296_Leite_S1", mode="first_block", batch_prefix="soja")
        self.assertIsNotNone(res_pref)
        assert res_pref is not None
        self.assertEqual(res_pref[0], "1296")
        self.assertFalse(res_pref[1])


if __name__ == "__main__":
    unittest.main()
