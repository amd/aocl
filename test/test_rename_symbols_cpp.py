# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import unittest


_THIS_DIR = os.path.dirname(__file__)
_RENAME_SCRIPT = os.path.abspath(os.path.join(_THIS_DIR, '..', 'symbol_rename', 'rename_engine_linux.py'))

spec = importlib.util.spec_from_file_location('rename_engine_linux', _RENAME_SCRIPT)
rename_symbols = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rename_symbols)


class TestCppMangledRenaming(unittest.TestCase):
    def test_regular_nested_name(self):
        sym = '_ZN3foo3barEv'
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(sym, 'AOCL_'),
            '_ZN8AOCL_foo3barEv'
        )

    def test_regular_nested_name_without_trailing_underscore_prefix(self):
        sym = '_ZN3foo3barEv'
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(sym, 'aocl'),
            '_ZN7aoclfoo3barEv'
        )

    def test_namespace_coincidentally_starting_with_bare_prefix_is_still_renamed(self):
        # Regression: a prefix with no trailing separator (e.g. "aocl") is also
        # a coincidental TEXTUAL prefix of unrelated AOCL namespaces such as
        # "aoclsparse" -- it must still get renamed (to "aoclaoclsparse"), not
        # skipped as "already prefixed". Skipping it left AOCL-Sparse's
        # namespace/type tags out of sync with its always-renamed function
        # symbols, breaking compilation of consumers that uniformly apply the
        # prefix (e.g. renamed-symbol test harnesses).
        sym = '_ZN10aoclsparse2mvEv'  # namespace aoclsparse { void mv(); }
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(sym, 'aocl'),
            '_ZN14aoclaoclsparse2mvEv'
        )

    def test_namespace_starting_with_prefix_is_still_renamed(self):
        sym = '_ZN6aocl_x3fooEv'  # namespace aocl_x { void foo(); }
        renamed = rename_symbols.rename_mangled_symbol_with_namespace(sym, 'aocl_')
        self.assertEqual(renamed, '_ZN11aocl_aocl_x3fooEv')
        ns_map = rename_symbols.build_namespace_rename_map({sym: renamed})
        self.assertIn('namespace aocl_aocl_x {',
                      rename_symbols.apply_namespace_renames('namespace aocl_x {', ns_map))

    def test_mangled_type_starting_with_prefix_is_still_renamed(self):
        symbol = '_ZN3foo3barE21aocl_compression_desc'
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(
                symbol, 'aocl_', type_names={'aocl_compression_desc'}),
            '_ZN8aocl_foo3barE26aocl_aocl_compression_desc'
        )

    def test_const_qualified_nested_name(self):
        sym = '_ZNK3foo3barEv'
        # Validate broad "any user prefix" behavior:
        # - preserve caller case
        # - strip non [A-Za-z0-9_]
        # - preserve trailing underscore intent (no forced underscore)
        prefixes = [
            'AOCL_', 'aocl', 'MYLIB52_', 'myLib', 'aocl-52',
            '  my-pre.fix  ', '___', '', '%%%'
        ]

        for prefix in prefixes:
            token = re.sub(r'[^A-Za-z0-9_]', '', prefix)
            with self.subTest(prefix=prefix):
                if not token:
                    # Empty normalized token -> no rewrite.
                    self.assertEqual(
                        rename_symbols.rename_mangled_symbol_with_namespace(sym, prefix),
                        sym
                    )
                    continue

                replaced = f'{token}foo'
                expected = f'_ZNK{len(replaced)}{replaced}3barEv'
                self.assertEqual(
                    rename_symbols.rename_mangled_symbol_with_namespace(sym, prefix),
                    expected
                )

    def test_local_name_nested_owner(self):
        sym = '_ZZN3foo3barEvE5local'
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(sym, 'AOCL_'),
            '_ZZN8AOCL_foo3barEvE5local'
        )

    def test_vtable_typeinfo_and_typeinfo_name(self):
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZTVN3foo3BarE', 'AOCL_'),
            '_ZTVN8AOCL_foo3BarE'
        )
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZTIN3foo3BarE', 'AOCL_'),
            '_ZTIN8AOCL_foo3BarE'
        )
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZTSN3foo3BarE', 'AOCL_'),
            '_ZTSN8AOCL_foo3BarE'
        )
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZTTN3foo3BarE', 'AOCL_'),
            '_ZTTN8AOCL_foo3BarE'
        )

    def test_thunk_and_guard_patterns(self):
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZThn16_N3foo3barEv', 'AOCL_'),
            '_ZThn16_N8AOCL_foo3barEv'
        )
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZTv0_n24_N3foo3barEv', 'AOCL_'),
            '_ZTv0_n24_N8AOCL_foo3barEv'
        )
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace('_ZGVZN3foo3barEvE1x', 'AOCL_'),
            '_ZGVZN8AOCL_foo3barEvE1x'
        )

    def test_replace_not_wrap_preserves_substitutions(self):
        # Regression for same-depth substitution stability (NS0_ stays valid).
        sym = '_ZN4alcp5utils5CpuId12cpuHasAvx512ENS0_11Avx512FlagsE'
        self.assertEqual(
            rename_symbols.rename_mangled_symbol_with_namespace(sym, 'AOCL_52_'),
            '_ZN12AOCL_52_alcp5utils5CpuId12cpuHasAvx512ENS0_11Avx512FlagsE'
        )

    def test_std_symbols_are_not_renamed(self):
        std_syms = [
            '_ZSt4cout',
            '_ZNSt6vectorIiSaIiEE5beginEv',
            '_ZTSSt23_Sp_counted_ptr_inplaceIN4alcp6digest4Sha2IL15_alc_digest_len256EEESaIvELN9__gnu_cxx12_Lock_policyE2EE',
            '_ZTVNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE',
        ]
        for sym in std_syms:
            with self.subTest(sym=sym):
                self.assertTrue(rename_symbols.is_std_mangled_symbol(sym))
                self.assertEqual(rename_symbols.rename_mangled_symbol_with_namespace(sym, 'AOCL_'), sym)
                self.assertFalse(rename_symbols.should_rename_symbol(sym, 'AOCL_'))

    def test_c_symbol_prefixing_unchanged(self):
        self.assertEqual(rename_symbols.get_intelligent_prefix('cblas_dgemm', 'AOCL_'), 'aocl_')
        self.assertEqual(rename_symbols.get_intelligent_prefix('DGEMM_', 'AOCL_'), 'AOCL_')

    def test_generate_mapping_skips_noop_mangled(self):
        symbols = [
            '_ZTSFvE',            # not nested -> no-op for C++ renaming
            '_ZN3foo3barEv',      # nested -> should rename
            '_ZSt4cout',          # std -> should skip
            'dgemm_',             # C symbol -> should rename
            'aocl_symbol_name',   # existing prefix -> still rename
        ]

        with tempfile.NamedTemporaryFile(mode='w+', delete=False) as tf:
            map_path = tf.name

        try:
            mapping = rename_symbols.generate_mapping(symbols, 'AOCL_', map_path)
            self.assertNotIn('_ZTSFvE', mapping)
            self.assertNotIn('_ZSt4cout', mapping)
            self.assertEqual(mapping['_ZN3foo3barEv'], '_ZN8AOCL_foo3barEv')
            self.assertEqual(mapping['dgemm_'], 'aocl_dgemm_')
            self.assertEqual(mapping['aocl_symbol_name'], 'aocl_aocl_symbol_name')
        finally:
            if os.path.exists(map_path):
                os.remove(map_path)

    def test_generate_mapping_mangled_prefix_without_trailing_underscore(self):
        symbols = ['_ZN3foo3barEv']

        with tempfile.NamedTemporaryFile(mode='w+', delete=False) as tf:
            map_path = tf.name

        try:
            mapping = rename_symbols.generate_mapping(symbols, 'aocl', map_path)
            self.assertEqual(mapping['_ZN3foo3barEv'], '_ZN7aoclfoo3barEv')
        finally:
            if os.path.exists(map_path):
                os.remove(map_path)

    def test_namespace_rename_map_and_header_rewrite(self):
        symbol_mapping = {
            '_ZN4alcp5utils5CpuId12cpuHasAvx512ENS0_11Avx512FlagsE':
                '_ZN12AOCL_52_alcp5utils5CpuId12cpuHasAvx512ENS0_11Avx512FlagsE'
        }

        ns_map = rename_symbols.build_namespace_rename_map(symbol_mapping)
        self.assertEqual(ns_map, {'alcp': 'AOCL_52_alcp'})

        header_in = (
            'namespace alcp::utils {\n'
            'using namespace alcp;\n'
            'alcp::utils::CpuId x;\n'
            '} // namespace alcp::utils\n'
        )
        header_out = rename_symbols.apply_namespace_renames(header_in, ns_map)

        self.assertIn('namespace AOCL_52_alcp::utils {', header_out)
        self.assertIn('using namespace AOCL_52_alcp;', header_out)
        self.assertIn('AOCL_52_alcp::utils::CpuId x;', header_out)
        self.assertIn('} // namespace AOCL_52_alcp::utils', header_out)

    def test_api_family_prefix_map_and_header_rewrite(self):
        symbol_mapping = {
            'cblas_sgemm': 'aocl_52_cblas_sgemm',
            'lapacke_dgesv': 'aocl_52_lapacke_dgesv',
            'da_options_set_int': 'mylib_52da_options_set_int',
        }

        api_map = rename_symbols.build_api_prefix_rename_map(symbol_mapping)
        self.assertEqual(api_map.get('cblas_'), 'aocl_52_cblas_')
        self.assertEqual(api_map.get('lapacke_'), 'aocl_52_lapacke_')
        self.assertEqual(api_map.get('da_'), 'mylib_52da_')

        header_in = (
            'inline void cblas_gemm();\n'
            'inline void lapacke_foo();\n'
            'typedef da_status da_resfun_t_d(da_int n, const double *x, double *r, void *udata);\n'
            'da_status da_datastore_options_get_string(da_datastore store, const char *option, char *value, da_int lvalue);\n'
            'void user() { cblas_gemm(); lapacke_foo(); da_datastore_options_get_string(store, option, value, lvalue); }\n'
        )
        header_out = rename_symbols.apply_api_prefix_renames(header_in, api_map)

        self.assertIn('inline void aocl_52_cblas_gemm();', header_out)
        self.assertIn('inline void aocl_52_lapacke_foo();', header_out)
        self.assertIn('da_status mylib_52da_datastore_options_get_string(', header_out)
        self.assertIn('aocl_52_cblas_gemm();', header_out)
        self.assertIn('aocl_52_lapacke_foo();', header_out)
        self.assertIn('mylib_52da_datastore_options_get_string(store, option, value, lvalue);', header_out)
        # Ensure DA type names are not accidentally rewritten.
        self.assertIn('da_status', header_out)
        self.assertIn('da_datastore', header_out)
        self.assertIn('da_int', header_out)
        self.assertIn('typedef da_status da_resfun_t_d(', header_out)

    def test_api_family_rewrite_preserves_spacing_before_paren(self):
        symbol_mapping = {
            'cblas_sgemm': 'aocl_52_cblas_sgemm',
        }

        api_map = rename_symbols.build_api_prefix_rename_map(symbol_mapping)
        header_in = 'inline void cblas_gemm   (int m, int n);\n'
        header_out = rename_symbols.apply_api_prefix_renames(header_in, api_map)

        self.assertIn('aocl_52_cblas_gemm   (int m, int n);', header_out)

    def test_cpp_wrapper_namespace_and_identifier_fallback_rewrite(self):
        symbol_mapping = {
            'cblas_sgemm': 'mylib_52_cblas_sgemm',
        }

        api_map = rename_symbols.build_api_prefix_rename_map(symbol_mapping)
        self.assertEqual(api_map.get('cblas_'), 'mylib_52_cblas_')
        self.assertEqual(rename_symbols.infer_wrapper_prefix(api_map), 'mylib_52_')
        self.assertEqual(
            rename_symbols.build_cpp_namespace_fallback_map(api_map),
            {'blis': 'mylib_52_blis', 'libflame': 'mylib_52_libflame'}
        )

        with tempfile.TemporaryDirectory() as td:
            blis_header = os.path.join(td, 'blis.hh')
            with open(blis_header, 'w', encoding='utf-8') as f:
                f.write(
                    'namespace blis {\n'
                    'template<typename T>\n'
                    'inline void rotg(T *a, T *b, T *c, T *s) { mylib_52_cblas_rotg(a, b, c, s); }\n'
                    'inline void use_it(float *a, float *b, float *c, float *s) { rotg(a, b, c, s); }\n'
                    '} // namespace blis\n'
                )

            changed = rename_symbols.rename_prototypes_in_header_fast(
                blis_header,
                symbol_mapping,
                namespace_renames={},
                api_prefix_renames=api_map,
            )
            self.assertTrue(changed)

            with open(blis_header, 'r', encoding='utf-8') as f:
                updated = f.read()

            self.assertIn('namespace mylib_52_blis {', updated)
            self.assertIn('inline void mylib_52_rotg(', updated)
            self.assertIn('mylib_52_rotg(a, b, c, s);', updated)
            self.assertIn('mylib_52_cblas_rotg(a, b, c, s);', updated)
            self.assertIn('// namespace mylib_52_blis', updated)

            libflame_header = os.path.join(td, 'libflame_interface.hh')
            with open(libflame_header, 'w', encoding='utf-8') as f:
                f.write(
                    'namespace libflame {\n'
                    'inline void potrf(char* uplo) { }\n'
                    'inline void call_it(char* uplo) { potrf(uplo); }\n'
                    '} // namespace libflame\n'
                )

            changed = rename_symbols.rename_prototypes_in_header_fast(
                libflame_header,
                symbol_mapping,
                namespace_renames={},
                api_prefix_renames=api_map,
            )
            self.assertTrue(changed)

            with open(libflame_header, 'r', encoding='utf-8') as f:
                updated = f.read()

            self.assertIn('namespace mylib_52_libflame {', updated)
            self.assertIn('inline void mylib_52_potrf(', updated)
            self.assertIn('mylib_52_potrf(uplo);', updated)
            self.assertIn('// namespace mylib_52_libflame', updated)

    def test_aocl_lib_type_enum_renames_coincidental_prefix(self):
        # Regression for the AOCL-Sparse + "aocl"/"AOCL" prefix bug: a name
        # like "aoclsparse_mat_descr" textually starts with the bare prefix
        # "aocl" by coincidence, not because it already carries an
        # "aocl"-branding token, so it must still be renamed like every other
        # collected AOCL type/enum name.
        names = {'aoclsparse_mat_descr', 'aoclsparse_status'}
        header_in = 'aoclsparse_status f(aoclsparse_mat_descr *d);\n'
        header_out = rename_symbols.apply_aocl_lib_type_enum_renames(header_in, 'aocl', names)
        self.assertIn('aoclaoclsparse_status f(aoclaoclsparse_mat_descr *d);', header_out)

    def test_aocl_lib_type_enum_renames_existing_prefix(self):
        names = {'aocl_compression_desc', 'aoclsparse_mat_descr'}
        header_in = 'aocl_compression_desc c; aoclsparse_mat_descr d;\n'
        header_out = rename_symbols.apply_aocl_lib_type_enum_renames(header_in, 'aocl_', names)
        self.assertIn('aocl_aocl_compression_desc c;', header_out)
        self.assertIn('aocl_aoclsparse_mat_descr d;', header_out)

    def test_cpp_namespace_fallback_not_derived_from_da_only_mapping(self):
        symbol_mapping = {
            'da_options_set_int': 'mylib_52da_options_set_int',
        }

        api_map = rename_symbols.build_api_prefix_rename_map(symbol_mapping)
        self.assertEqual(api_map.get('da_'), 'mylib_52da_')
        self.assertEqual(rename_symbols.build_cpp_namespace_fallback_map(api_map), {})


@unittest.skipUnless(os.name == 'nt', 'Windows rename engine requires Windows')
class TestWindowsRenameEngine(unittest.TestCase):
    def test_namespace_and_compression_prefixes(self):
        powershell = shutil.which('powershell.exe') or shutil.which('pwsh.exe')
        compiler = shutil.which('clang-cl.exe')
        nm = shutil.which('llvm-nm.exe')
        if not all((powershell, compiler, nm)):
            self.skipTest('PowerShell, clang-cl and llvm-nm are required')

        script = os.path.abspath(os.path.join(
            _THIS_DIR, '..', 'symbol_rename', 'rename_engine_windows.ps1'))
        with tempfile.TemporaryDirectory() as td:
            source = os.path.join(td, 'fixture.cpp')
            obj = os.path.join(td, 'fixture.obj')
            with open(source, 'w', encoding='utf-8') as f:
                f.write('extern "C" int aocl_symbol_name() { return 0; }\n'
                        'struct aocl_compression_desc { int value; };\n'
                        'namespace aoclsparse { template<class T> void mv(T) {} '
                        'template void mv<float>(float); }\n'
                        'namespace aocl_ready { void f(aocl_compression_desc) {} }\n')
            subprocess.run([compiler, '/nologo', '/c', source, '/Fo' + obj],
                           check=True, capture_output=True, text=True)
            for prefix in ('aocl', 'aocl_'):
                with self.subTest(prefix=prefix):
                    inc = os.path.join(td, prefix)
                    os.mkdir(inc)
                    sparse = os.path.join(inc, 'aoclsparse.hpp')
                    compression = os.path.join(inc, 'aocl_compression.h')
                    with open(sparse, 'w', encoding='utf-8') as f:
                        f.write('namespace aoclsparse { template<class T> void mv(T); }\n'
                                'namespace aocl_ready { void f(); }\n')
                    with open(compression, 'w', encoding='utf-8') as f:
                        f.write('typedef struct aocl_compression_desc { int value; } '
                                'aocl_compression_desc;\n')
                    mapping = os.path.join(td, prefix + '.txt')
                    common = [powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                              '-File', script]
                    subprocess.run(common + ['-Mode', 'map', '-LibFile', obj, '-LlvmNm', nm,
                                             '-OutMap', mapping, '-Prefix', prefix,
                                             '-IncludeDir', inc],
                                   check=True, capture_output=True, text=True)
                    with open(mapping, encoding='ascii') as f:
                        pairs = dict(line.rstrip().split(' ', 1) for line in f if line.strip())
                    self.assertEqual(pairs['aocl_symbol_name'], prefix + 'aocl_symbol_name')
                    sparse_pair = next((old, new) for old, new in pairs.items()
                                       if old.startswith('??$mv@M@aoclsparse@@'))
                    self.assertIn('@' + prefix + 'aoclsparse@@', sparse_pair[1])
                    ready = next(new for old, new in pairs.items() if '@aocl_ready@@' in old)
                    self.assertIn('@' + prefix + 'aocl_ready@@', ready)
                    self.assertIn('U' + prefix + 'aocl_compression_desc@', ready)

                    subprocess.run(common + ['-Mode', 'headers', '-MapFile', mapping,
                                             '-IncludeDir', inc, '-UpperPrefix', prefix.upper()],
                                   check=True, capture_output=True, text=True)
                    with open(sparse, encoding='utf-8') as f:
                        header = f.read()
                    self.assertIn('namespace ' + prefix + 'aoclsparse', header)
                    self.assertIn('namespace ' + prefix + 'aocl_ready', header)
                    with open(compression, encoding='utf-8') as f:
                        expected = prefix + 'aocl_compression_desc'
                        self.assertIn('} ' + expected + ';', f.read())


if __name__ == '__main__':
    unittest.main()
