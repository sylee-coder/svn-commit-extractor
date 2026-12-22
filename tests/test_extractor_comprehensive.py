import datetime
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import svn_extractor as se  # noqa: E402


class RevisionInputTest(unittest.TestCase):
    def test_single_and_r_prefix(self):
        self.assertEqual(se.parse_revision_input('27376'), [(27376, 27376)])
        self.assertEqual(se.parse_revision_input('r27376'), [(27376, 27376)])
        self.assertEqual(se.parse_revision_input('R27376'), [(27376, 27376)])

    def test_range_mixed_reversed_and_dedup(self):
        self.assertEqual(
            se.parse_revision_input(' 27387:27376 , r27376 , 27376 , r27390:r27395 '),
            [(27376, 27376), (27376, 27387), (27390, 27395)],
        )

    def test_invalid_revisions_rejected(self):
        for bad in ('', '   ', '0', '-5', 'abc', '10:20:30', '10,', ',10', 'r', '10:0', '１２３'):
            self.assertIsNone(se.parse_revision_input(bad), bad)


class FileFilterTest(unittest.TestCase):
    def test_tokens_normalization_and_roundtrip(self):
        tokens = se.filter_tokens_from_text('java, .JSP; !*.CSS ; pub/web/ ; ; java')
        self.assertEqual(tokens, ['*.jsp', '!*.css', 'pub/web/*', '*.java'])
        self.assertEqual(se.filter_text_from_tokens(tokens), '*.jsp; !*.css; pub/web/*; *.java')

    def test_opposite_polarity_tokens_cannot_coexist(self):
        self.assertEqual(se.filter_tokens_from_text('*.java; !*.java'), ['!*.java'])
        self.assertEqual(se.filter_tokens_from_text('!*.jsp; *.jsp'), ['*.jsp'])

    def test_include_and_exclude_matching(self):
        ff = se.parse_file_filter('*.jsp; *.css; !*layout.css; !pub/legacy/')
        self.assertTrue(se.passes_filter('src/main/webapp/WEB-INF/jsp/Login.JSP', ff))
        self.assertTrue(se.passes_filter('src/main/webapp/css/main.css', ff))
        self.assertFalse(se.passes_filter('src/main/webapp/css/onschool/layout.css', ff))
        self.assertFalse(se.passes_filter('src/main/webapp/pub/legacy/old.jsp', ff))
        self.assertFalse(se.passes_filter('src/main/java/App.java', ff))

    def test_empty_filter_allows_all(self):
        ff = se.parse_file_filter('')
        self.assertTrue(se.passes_filter('any/path/한글파일.java', ff))
        self.assertEqual(se.describe_filter(ff), '')


class SourcePathAndPackageTest(unittest.TestCase):
    def test_source_relative_path_rules(self):
        self.assertEqual(se.source_relative_path('src/main/java/com/a/B.java'), 'com/a/B.java')
        self.assertEqual(se.source_relative_path('src/main/resources/sql/a.xml'), 'sql/a.xml')
        self.assertEqual(se.source_relative_path('modA/src/resources/msg.properties'), 'msg.properties')
        self.assertEqual(se.source_relative_path('src/legacy/config.xml'), 'legacy/config.xml')
        self.assertIsNone(se.source_relative_path('src/main/webapp/WEB-INF/jsp/a.jsp'))
        self.assertIsNone(se.source_relative_path('src/test/java/com/a/BTest.java'))
        self.assertIsNone(se.source_relative_path('pom.xml'))

    def test_java_package_parsing_with_bom_and_package_word(self):
        with tempfile.TemporaryDirectory() as tmp:
            java_file = os.path.join(tmp, 'Demo.java')
            # BOM + 패키지 이름에 'package' 단어 포함 + 뒤 주석
            with open(java_file, 'w', encoding='utf-8-sig') as f:
                f.write('// comment\npackage com.my.packageutils.core; // trailing\npublic class Demo {}\n')
            self.assertEqual(
                se.parse_java_package(java_file),
                os.path.join('com', 'my', 'packageutils', 'core'),
            )

    def test_repo_path_normalization(self):
        xml = b'<?xml version="1.0"?><info><entry><relative-url>^/trunk/klic.nForU</relative-url></entry></info>'
        prefix = se.parse_svn_info_rel_url(xml)
        self.assertEqual(prefix, '/trunk/klic.nForU')
        self.assertEqual(
            se.normalize_repo_path('/trunk/klic.nForU/src/main/java/A.java', prefix),
            'src/main/java/A.java',
        )
        # prefix 없을 때 프로젝트 폴더명 폴백
        self.assertEqual(
            se.normalize_repo_path('/branches/v3/klic.nForU/src/main/webapp/a.jsp', '', '/ws/klic.nForU'),
            'src/main/webapp/a.jsp',
        )


class UniqueTargetAndSvnFallbackTest(unittest.TestCase):
    def test_unique_target_dir_avoids_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixed = datetime.datetime(2026, 12, 22, 14, 30, 0)
            d1 = se.make_unique_target_dir(tmp, now=fixed)
            d2 = se.make_unique_target_dir(tmp, now=fixed)
            d3 = se.make_unique_target_dir(tmp, now=fixed)
            self.assertTrue(d1.endswith('20261222143000'))
            self.assertTrue(d2.endswith('20261222143000_2'))
            self.assertTrue(d3.endswith('20261222143000_3'))
            self.assertTrue(all(os.path.isdir(d) for d in (d1, d2, d3)))

    def test_missing_svn_binary_returns_clean_error(self):
        rc, out, err = se.run_svn('/nonexistent/svn_missing_binary', ['--version'], '.')
        self.assertEqual(rc, -1)
        self.assertEqual(out, b'')
        self.assertIn('찾을 수 없습니다', err)


class EndToEndExtractionAndPreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = os.path.join(self.tmp.name, 'myproj')
        self.out_base = os.path.join(self.tmp.name, 'out')
        os.makedirs(self.proj)
        os.makedirs(self.out_base)

        # 파일 트리 구성: Java(정상+내부클래스), Java(미빌드), Java(구버전 .class), 리소스(XML), JSP(한글경로), Test Java
        self._write('src/main/java/com/app/GoodCtrl.java', 'package com.app;\npublic class GoodCtrl {}\n')
        self._write('src/main/java/com/app/MissingClsCtrl.java', 'package com.app;\npublic class MissingClsCtrl {}\n')
        self._write('src/main/java/com/app/StaleCtrl.java', 'package com.app;\npublic class StaleCtrl {}\n')
        self._write('src/main/resources/sql/query.xml', '<sql/>')
        self._write('src/main/webapp/WEB-INF/jsp/한글화면.jsp', '<jsp/>')
        self._write('src/main/webapp/css/layout.css', 'body{}')
        self._write('src/test/java/com/app/GoodCtrlTest.java', 'package com.app;\nclass GoodCtrlTest {}\n')

        # WEB-INF/classes 빌드 결과물
        cls_good = self._write('src/main/webapp/WEB-INF/classes/com/app/GoodCtrl.class', 'bin')
        self._write('src/main/webapp/WEB-INF/classes/com/app/GoodCtrl$1.class', 'inner')
        cls_stale = self._write('src/main/webapp/WEB-INF/classes/com/app/StaleCtrl.class', 'oldbin')

        now = time.time()
        os.utime(cls_good, (now + 10, now + 10))
        os.utime(cls_stale, (now - 100, now - 100))

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, rel, content):
        full = os.path.join(self.proj, rel.replace('/', os.sep))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(content)
        return full

    def test_preflight_preview_detects_missing_stale_and_webinf(self):
        commits = [{
            'revision': 500,
            'author': 'sylee',
            'time': datetime.datetime(2026, 12, 22, 10, 0),
            'message': '배포 테스트',
            'paths': [
                ('M', '/trunk/myproj/src/main/java/com/app/GoodCtrl.java'),
                ('M', '/trunk/myproj/src/main/java/com/app/MissingClsCtrl.java'),
                ('M', '/trunk/myproj/src/main/java/com/app/StaleCtrl.java'),
                ('M', '/trunk/myproj/src/main/resources/sql/query.xml'),
                ('A', '/trunk/myproj/src/main/webapp/WEB-INF/jsp/한글화면.jsp'),
                ('D', '/trunk/myproj/src/main/webapp/css/old.css'),
                ('M', '/trunk/myproj/src/main/webapp/css/layout.css'),
            ],
        }]
        plan = se.build_preflight_preview(
            commits, {500}, '/trunk/myproj', self.proj,
            extract_class=True, file_filter=se.parse_file_filter('!layout.css'),
        )
        # 원본 5개(Good, MissingCls, Stale, query.xml, 한글화면.jsp), WEB-INF 4개(Good+Good$1, Stale, query.xml)
        self.assertEqual(plan['orig_count'], 5)
        self.assertEqual(plan['webinf_count'], 4)
        self.assertEqual(plan['total_extract'], 9)
        self.assertEqual(plan['deleted_count'], 1)
        self.assertEqual(plan['filtered_count'], 1)
        # MissingClsCtrl(.class 미빌드) + StaleCtrl(.class 구버전) = 2건 확인 필요
        self.assertEqual(plan['warn_count'], 2)

    def test_full_extraction_engine_with_mocked_svn(self):
        diff_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<diff><paths>'
            '<path item="modified" kind="file">src/main/java/com/app/GoodCtrl.java</path>'
            '<path item="modified" kind="file">src/main/java/com/app/MissingClsCtrl.java</path>'
            '<path item="modified" kind="file">src/main/java/com/app/StaleCtrl.java</path>'
            '<path item="modified" kind="file">src/main/resources/sql/query.xml</path>'
            '<path item="added" kind="file">src/main/webapp/WEB-INF/jsp/한글화면.jsp</path>'
            '<path item="modified" kind="file">src/test/java/com/app/GoodCtrlTest.java</path>'
            '<path item="deleted" kind="file">src/main/java/com/app/DeletedCtrl.java</path>'
            '<path item="modified" kind="file">src/main/webapp/css/layout.css</path>'
            '<path item="none" kind="file">src/main/webapp/prop_only.txt</path>'
            '</paths></diff>'
        ).encode('utf-8')

        status_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<status><target path=".">'
            '<entry path="src/main/webapp/WEB-INF/jsp/한글화면.jsp">'
            '<wc-status item="modified" revision="500"><commit revision="500"/></wc-status></entry>'
            '<entry path="src/main/java/com/app/GoodCtrl.java">'
            '<wc-status item="normal" revision="500"><commit revision="490"/></wc-status></entry>'
            '</target></status>'
        ).encode('utf-8')

        def fake_run_svn(_exe, args, _cwd):
            if args[0] == 'diff':
                return 0, diff_xml, ''
            if args[0] == 'status':
                return 0, status_xml, ''
            return 1, b'', 'unexpected'

        # 헤드리스 호환 더미 UI 래퍼로 extract_files 직접 실행 검증
        app = object.__new__(se.SVNExtractorApp)
        app._closing = False
        app._cancel_event = se.threading.Event()
        app._log_lines = []
        app._last_log_tag = None
        app._last_manifest_text = ''
        captured = {}

        app.log = lambda msg: app._log_lines.append(msg)
        app.set_status = lambda *a, **kw: None
        app._ui = lambda fn: fn()
        app._set_running = lambda running: None
        app._draw_status_dot = lambda col: None
        app._open_drawer_tab = lambda tab: None
        app.var_status = mock.MagicMock()
        app.progress = mock.MagicMock()

        def fake_finish(tp, res, cancelled):
            captured['target_path'] = tp
            captured['result'] = res
            captured['cancelled'] = cancelled

        app.finish = fake_finish

        with mock.patch.object(se, 'run_svn', side_effect=fake_run_svn):
            app.extract_files(self.proj, [(500, 500)], self.out_base, extract_class=True, filter_text='!layout.css')

        self.assertIn('result', captured)
        res = captured['result']
        tp = captured['target_path']
        self.assertFalse(captured['cancelled'])

        # 복사 확인: 원본 6개 (Good, MissingCls, Stale, query.xml, 한글화면.jsp, GoodCtrlTest)
        self.assertEqual(len(res.copied), 6)
        # WEB-INF: GoodCtrl.class + GoodCtrl$1.class + StaleCtrl.class + query.xml = 4개 (Test 소스는 제외)
        self.assertEqual(res.extra_count, 4)
        self.assertEqual(len(res.deleted), 1)
        self.assertIn('DeletedCtrl.class', res.deleted[0][1])
        self.assertEqual(res.filtered_out, ['src/main/webapp/css/layout.css'])
        self.assertEqual(res.props_only, ['src/main/webapp/prop_only.txt'])

        # 경고 집계 확인: 누락(.class 1) + 로컬변경(한글화면.jsp 1) + WC미반영(GoodCtrl r490<500 1) + 구버전.class(StaleCtrl 1) = 4건
        self.assertEqual(len(res.missing), 1)
        self.assertEqual(len(res.local_changed), 1)
        self.assertEqual(len(res.rev_mismatch), 1)
        self.assertEqual(len(res.stale_class), 1)
        self.assertEqual(res.check_count(), 4)

        # 실제 디스크 산출물 검증
        self.assertTrue(os.path.exists(os.path.join(tp, 'src', 'main', 'webapp', 'WEB-INF', 'classes', 'com', 'app', 'GoodCtrl$1.class')))
        self.assertTrue(os.path.exists(os.path.join(tp, 'src', 'main', 'webapp', 'WEB-INF', 'classes', 'sql', 'query.xml')))
        self.assertTrue(os.path.exists(os.path.join(tp, 'src', 'main', 'webapp', 'WEB-INF', 'jsp', '한글화면.jsp')))
        self.assertTrue(os.path.exists(os.path.join(tp, se.MANIFEST_NAME)))
        with open(os.path.join(tp, se.MANIFEST_NAME), 'r', encoding='utf-8-sig') as mf:
            manifest = mf.read()
        self.assertIn('DeletedCtrl.class', manifest)
        self.assertIn('한글화면.jsp', manifest)
        self.assertIn('[확인 필요] 4개', manifest)


class GuiSmokeTest(unittest.TestCase):
    def test_app_boot_interactions_and_theme_switch(self):
        loaded = se.load_bundled_fonts()
        self.assertGreaterEqual(loaded, 2)
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest('GUI display unavailable')
            return

        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, 'sample_proj')
            out_dir = os.path.join(tmp, 'out')
            os.makedirs(os.path.join(proj, 'src', 'main', 'java', 'com', 'demo'))
            os.makedirs(os.path.join(proj, 'src', 'main', 'webapp', 'WEB-INF', 'classes', 'com', 'demo'))
            os.makedirs(out_dir)

            java_p = os.path.join(proj, 'src', 'main', 'java', 'com', 'demo', 'Hello.java')
            cls_p = os.path.join(proj, 'src', 'main', 'webapp', 'WEB-INF', 'classes', 'com', 'demo', 'Hello.class')
            with open(java_p, 'w', encoding='utf-8') as f:
                f.write('package com.demo;\npublic class Hello {}\n')
            with open(cls_p, 'w', encoding='utf-8') as f:
                f.write('bin')
            now = time.time()
            os.utime(cls_p, (now + 5, now + 5))

            cfg_file = os.path.join(tmp, 'svn_extractor_config.json')
            with mock.patch.object(se, 'get_config_path', return_value=cfg_file):
                app = se.SVNExtractorApp(root)
                root.update_idletasks()
                self.assertIn(app.font_family.lower(), ('나눔고딕', 'nanumgothic'))
                self.assertEqual(app.mono_family, app.font_family)

                # 프로젝트/출력 경로 설정
                app.var_project_path.set(proj)
                app.var_target_path.set(out_dir)
                app._update_context_labels()

                # 히스토리 로드 시뮬레이션 → 커밋 체크 → 사전 점검 KPI/Audit 렌더링
                sample_commits = [{
                    'revision': 27979,
                    'author': 'sylee',
                    'time': datetime.datetime(2026, 12, 22, 10, 30),
                    'message': '데모 컨트롤러 수정\n세부 내역',
                    'paths': [('M', '/trunk/sample_proj/src/main/java/com/demo/Hello.java')],
                }]
                app._query_seq += 1
                app._on_history_loaded(app._query_seq, proj, sample_commits, '/trunk/sample_proj', None)
                app._toggle_commit('27979')
                root.update_idletasks()

                self.assertEqual(app.var_revision.get(), '27979')
                self.assertEqual(app._kpi_tiles['all'][2].cget('text'), '02')  # 원본 1 + .class 1
                self.assertEqual(app._kpi_tiles['warn'][2].cget('text'), '00')

                # 리비전 입력칸 직접 수정 시 체크박스 양방향 동기화 검증
                app.var_revision.set('')
                self.assertEqual(app._checked, set())
                app.var_revision.set('r27979')
                self.assertEqual(app._checked, {27979})

                # 감사 필터 탭 전환
                for tab_k in ('warn', 'ok', 'webinf', 'deleted', 'filtered', 'all'):
                    app._set_audit_filter(tab_k)

                # 필터 칩 추가 / 토글 / 삭제
                app.entry_filter_add.insert(0, 'java; !css')
                app._on_filter_add_enter()
                self.assertEqual(se.filter_tokens_from_text(app.var_filter.get()), ['*.java', '!*.css'])
                app._toggle_filter_chip(0)
                self.assertEqual(se.filter_tokens_from_text(app.var_filter.get()), ['!*.java', '!*.css'])
                app._remove_filter_chip(1)
                self.assertEqual(se.filter_tokens_from_text(app.var_filter.get()), ['!*.java'])
                app._apply_filter_preset('')
                self.assertEqual(app.var_filter.get(), '')

                # 테마 전환 (light -> dark -> light) 오류 없이 동작
                self.assertEqual(app._theme_name, 'light')
                app.toggle_theme()
                self.assertEqual(app._theme_name, 'dark')
                root.update_idletasks()
                app.toggle_theme()
                self.assertEqual(app._theme_name, 'light')
                root.update_idletasks()

                # 로그 서랍 열기/탭 전환/닫기
                app._open_drawer_tab('manifest')
                self.assertTrue(app._drawer_open)
                self.assertEqual(app._drawer_tab, 'manifest')
                app._open_drawer_tab('log')
                self.assertEqual(app._drawer_tab, 'log')
                app._toggle_drawer(False)
                self.assertFalse(app._drawer_open)

                # WEB-INF 토글 스위치 클릭
                app.toggle_webinf._on_click()
                self.assertFalse(app.var_extract_class.get())
                self.assertEqual(app._kpi_tiles['all'][2].cget('text'), '01')
                app.toggle_webinf._on_click()
                self.assertTrue(app.var_extract_class.get())
                self.assertEqual(app._kpi_tiles['all'][2].cget('text'), '02')

                # 실제 GUI 스레드에서 mocked SVN으로 전체 추출 실행 + 완료 배너 검증
                diff_xml = (
                    b'<?xml version="1.0" encoding="UTF-8"?><diff><paths>'
                    b'<path item="modified" kind="file">src/main/java/com/demo/Hello.java</path>'
                    b'</paths></diff>'
                )
                status_xml = (
                    b'<?xml version="1.0" encoding="UTF-8"?><status><target path=".">'
                    b'<entry path="src/main/java/com/demo/Hello.java">'
                    b'<wc-status item="normal" revision="27979"><commit revision="27979"/></wc-status></entry>'
                    b'</target></status>'
                )

                def fake_svn(_exe, args, _cwd):
                    return (0, diff_xml, '') if args[0] == 'diff' else (0, status_xml, '')

                with mock.patch.object(se, 'run_svn', side_effect=fake_svn):
                    app.extract_files(proj, [(27979, 27979)], out_dir, True, '')
                root.update()
                self.assertIsNotNone(app._last_target_path)
                self.assertTrue(os.path.isdir(app._last_target_path))
                self.assertTrue(os.path.exists(os.path.join(app._last_target_path, se.MANIFEST_NAME)))
                self.assertIn('추출 완료', app.lbl_banner.cget('text'))

                # 정상 종료
                app._on_close()


class DatePresetMojibakeAndBridgeTest(unittest.TestCase):
    def test_quick_date_ranges_match_user_expectation(self):
        today = datetime.date(2026, 12, 22)
        self.assertEqual(se.compute_quick_date_range('today', today), (today, today))
        # 어제는 반드시 어제 ~ 오늘!
        self.assertEqual(
            se.compute_quick_date_range('yesterday', today),
            (datetime.date(2026, 12, 21), today),
        )
        self.assertEqual(
            se.compute_quick_date_range('7d', today),
            (datetime.date(2026, 12, 16), today),
        )

    def test_fix_mojibake_repairs_cp949_in_latin1_and_keeps_utf8(self):
        garbled = 'mix ' + '블로그 오류 수정'.encode('cp949').decode('latin-1')
        self.assertEqual(se.fix_mojibake(garbled), 'mix 블로그 오류 수정')
        self.assertEqual(se.fix_mojibake('정상 한글 커밋 메시지'), '정상 한글 커밋 메시지')
        self.assertEqual(se.fix_mojibake('pure ascii message'), 'pure ascii message')

    def test_webview_bridge_state_history_and_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, 'cfg.json')
            proj = os.path.join(tmp, 'proj')
            os.makedirs(proj)
            with mock.patch.object(se, 'get_config_path', return_value=cfg):
                bridge = se.WebViewBridge()
                init = bridge.get_initial_state()
                self.assertEqual(init['theme'], 'light')
                self.assertTrue(init['extract_class'])

                saved = bridge.save_settings({'project_path': proj, 'file_filter': '*.java; !*.css', 'theme': 'dark'})
                self.assertEqual(saved['recent_projects'], [proj])

                bridge2 = se.WebViewBridge()
                init2 = bridge2.get_initial_state()
                self.assertEqual(init2['project_path'], proj)
                self.assertEqual(init2['filter_tokens'], ['*.java', '!*.css'])
                self.assertEqual(init2['theme'], 'dark')

                # ICO 생성 검증
                ico_path = os.path.join(tmp, 'test.ico')
                se.write_app_ico(ico_path)
                with open(ico_path, 'rb') as f:
                    hdr = f.read(6)
                self.assertEqual(hdr[:4], b'\x00\x00\x01\x00')

    def test_xml_sanitizer_and_bundle_tree(self):
        # 잘못된 XML 제어문자(\x00, \x07) 포함 로그도 안전 파싱
        dirty_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?><log>'
            b'<logentry revision="10"><author>sylee</author>'
            b'<date>2026-12-22T01:00:00.000000Z</date>'
            b'<paths><path action="M">/trunk/a.java</path></paths>'
            b'<msg>hello\x00\x07world</msg></logentry></log>'
        )
        parsed = se.parse_svn_log(dirty_xml, datetime.date(2026, 12, 22), datetime.date(2026, 12, 22))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]['message'], 'helloworld')
        # 완전히 깨진 XML도 예외 대신 None/빈 목록
        self.assertIsNone(se.parse_xml_safe(b'<broken'))
        self.assertEqual(se.parse_svn_log(b'<broken', datetime.date(2026, 12, 22), datetime.date(2026, 12, 22)), [])

        # 배포 폴더 트리 생성 검증 (삭제/누락/제외 항목은 트리에서 빠짐)
        tree_text = se.build_bundle_tree([
            {'status': 'ok', 'path': 'src/main/java/App.java'},
            {'status': 'webinf', 'path': 'WEB-INF/classes/App.class'},
            {'status': 'deleted', 'path': 'src/main/java/Old.java'},
            {'status': 'missing', 'path': 'src/main/java/Miss.java'},
        ], root_label='20261222163000')
        self.assertIn('20261222163000/', tree_text)
        self.assertIn('App.java', tree_text)
        self.assertIn('App.class', tree_text)
        self.assertIn(se.MANIFEST_NAME, tree_text)
        self.assertNotIn('Old.java', tree_text)
        self.assertNotIn('Miss.java', tree_text)


if __name__ == '__main__':
    unittest.main()
