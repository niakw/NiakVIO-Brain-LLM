import unittest

from niakvio_brain_llm.mutation_guard import validate_mutation

class MutationGuardTests(unittest.TestCase):
    def test_callbacks_are_valid_but_dynamic_function_and_eval_are_rejected(self):
        mutation = {'scope': 'provider_bloc', 'operation': 'upsert',
                    'family': 'terminal_resolution', 'find': 'return oldResolver();'}
        validate_mutation('demo', {**mutation,
            'replace': 'return rows.map(function(row){return row.url;});'})
        for expression in ('Function("return 1")()', 'new Function("return 1")()', 'eval(script)', 'process.env'):
            with self.subTest(expression=expression), self.assertRaisesRegex(ValueError, 'forbidden runtime capability'):
                validate_mutation('demo', {**mutation, 'replace': 'return ' + expression + ';'})

    def test_generated_bloc_rejects_contract_placeholder_family(self):
        mutation = {
            "scope": "provider_bloc",
            "operation": "upsert",
            "family": "snake_case_family",
            "find": "return oldResolver();",
            "replace": "return resolveTerminalMedia();",
        }
        with self.assertRaisesRegex(ValueError, "contract placeholder"):
            validate_mutation("demo", mutation)

    def test_generated_bloc_accepts_bounded_full_function_rewrite(self):
        replacement = "function resolve(page){/*" + ("x" * 1250) + "*/return page.url;}"
        self.assertGreater(len(replacement), 1200)
        self.assertLessEqual(len(replacement), 1800)
        validate_mutation("demo", {
            "scope": "provider_bloc",
            "operation": "upsert",
            "family": "terminal_resolution",
            "find": "function resolve(page){return page.url;}",
            "replace": replacement,
        })

    def test_generated_bloc_accepts_long_exact_find_anchor(self):
        find = 'function resolve(page){const marker="' + ("a" * 900) + '";return page.url;}'
        replace = 'function resolve(page){const marker="' + ("b" * 900) + '";return page.finalUrl||page.url;}'
        self.assertGreater(len(find), 320)
        self.assertLessEqual(len(find), 1800)
        validate_mutation("demo", {
            "scope": "provider_bloc",
            "operation": "upsert",
            "family": "terminal_resolution",
            "find": find,
            "replace": replace,
        })


    def test_regex_equivalent_force_mutation_is_not_causal(self):
        old = r'\s*["' + "'" + r']?\s*[:=]\s*'
        new = r'\s*["' + "'" + r']?\s*[=:]\s*'
        proposal = {"scope": "provider_bloc", "operation": "upsert",
                    "family": "catalogue_html_embed", "find": old, "replace": new}
        with self.assertRaisesRegex(ValueError, "semantic no-op"):
            validate_mutation("corsflix", proposal)
        validate_mutation("corsflix", {**proposal, "replace": new.replace("[=:]", "[:;]")})

    def test_identity_split_join_is_rejected_against_entire_owned_js(self):
        from niakvio_brain_llm.mutation_guard import reject_introduced_identity_split_join
        source = r'function extract(s){return s.split("\\/").join("/").replace(/x/g,"");}'
        find = r'\\/").join("/").replace('
        replacement = r'/").join("/").replace('
        self.assertEqual(source.count(find), 1)
        after = source.replace(find, replacement, 1)
        self.assertIn('.split("/").join("/")', after)
        with self.assertRaisesRegex(ValueError, "ineffective split/join identity"):
            reject_introduced_identity_split_join("moiflix", source, after)
        reject_introduced_identity_split_join(
            "moiflix", source, source.replace(find, r'/").join(":").replace(', 1)
        )

    def test_provider_data_set_allowed(self):
        validate_mutation("demo", {
            "scope": "provider_data",
            "operation": "set",
            "path": "candidate_api_recipe.base",
            "value": "https://api.real-provider.co",
        })

    def test_placeholder_api_url_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_data",
                "operation": "set",
                "path": "candidate_api_recipe.base",
                "value": "https://api.example",
            })

    def test_provider_bloc_rejects_synthetic_network_endpoint(self):
        with self.assertRaisesRegex(ValueError, "synthetic or non-provider network endpoint"):
            validate_mutation("demo", {
                "scope": "provider_bloc",
                "operation": "upsert",
                "family": "terminal_response_fallback",
                "find": "const responseUrl = response.url || row.url;",
                "replace": 'const responseUrl = response.url || row.url || "https://invalid.local/";',
            })

    def test_provider_patch_rejects_synthetic_network_endpoint(self):
        with self.assertRaisesRegex(ValueError, "synthetic or non-provider network endpoint"):
            validate_mutation(
                "demo",
                {
                    "scope": "provider_patch",
                    "operation": "unified_diff",
                    "path": "scripts/provider_patches/demo_runtime_v1.py",
                    "diff": (
                        "--- a/scripts/provider_patches/demo_runtime_v1.py\n"
                        "+++ b/scripts/provider_patches/demo_runtime_v1.py\n"
                        "@@ -1 +1 @@\n"
                        "-return response.url\n"
                        "+return response.url || 'https://fallback.test/'\n"
                    ),
                },
                allowed_patch_paths={"scripts/provider_patches/demo_runtime_v1.py"},
            )

    def test_file_like_provider_data_path_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_data",
                "operation": "set",
                "path": "engine_v2/providers/demo/mjs",
                "value": {"ua": "x"},
            })

    def test_unknown_provider_data_root_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_data",
                "operation": "set",
                "path": "randomThing.foo",
                "value": True,
            })

    def test_cross_provider_js_patch_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_js",
                "operation": "unified_diff",
                "path": "engine_v2/providers/other.mjs",
                "diff": "--- a\n+++ b\n@@\n-old\n+new",
            })

    def test_registered_provider_patch_allowed(self):
        validate_mutation(
            "demo",
            {
                "scope": "provider_patch",
                "operation": "unified_diff",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "diff": "--- a/scripts/provider_patches/demo_runtime_v1.py\n+++ b/scripts/provider_patches/demo_runtime_v1.py\n@@ -1 +1 @@\n-old\n+new",
            },
            allowed_patch_paths={"scripts/provider_patches/demo_runtime_v1.py"},
        )

    def test_unregistered_provider_patch_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation(
                "demo",
                {
                    "scope": "provider_patch",
                    "operation": "unified_diff",
                    "path": "scripts/provider_patches/other_runtime_v1.py",
                    "diff": "--- a/scripts/provider_patches/other_runtime_v1.py\n+++ b/scripts/provider_patches/other_runtime_v1.py\n@@ -1 +1 @@\n-old\n+new",
                },
                allowed_patch_paths={"scripts/provider_patches/demo_runtime_v1.py"},
            )

    def test_placeholder_diff_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_js",
                "operation": "unified_diff",
                "path": "engine_v2/providers/demo.mjs",
                "diff": "diff_to_replace_extractor",
            })

    def test_clipped_provider_patch_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation(
                "demo",
                {
                    "scope": "provider_patch",
                    "operation": "unified_diff",
                    "path": "scripts/provider_patches/demo_runtime_v1.py",
                    "diff": (
                        "--- scripts/provider_patches/demo_runtime_v1.py\n"
                        "+++ scripts/provider_patches/demo_runtime_v1.py\n"
                        "@@ -1 +1 @@\n"
                        "-old\n"
                        "+new /* clipped */\n"
                    ),
                },
                allowed_patch_paths={"scripts/provider_patches/demo_runtime_v1.py"},
            )

    def test_proto_path_rejected(self):
        with self.assertRaises(ValueError):
            validate_mutation("demo", {
                "scope": "provider_data",
                "operation": "set",
                "path": "__proto__.polluted",
                "value": True,
            })

if __name__ == "__main__":
    unittest.main()
