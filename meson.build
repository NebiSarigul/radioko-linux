# radioko for Linux: the build (meson setup build && meson install -C build; the Flatpak and the snap build it the same way).
project('radioko',
  version: '1.0.0',
  meson_version: '>= 0.62.0',
  license: 'GPL-3.0-or-later',
)

app_id = 'com.radioko.Radioko'
prefix = get_option('prefix')
datadir = prefix / get_option('datadir')
pkgdatadir = datadir / 'radioko'

conf = configuration_data()
conf.set('VERSION', meson.project_version())
conf.set('pkgdatadir', pkgdatadir)
configure_file(
  input: 'src/radioko.in',
  output: 'radioko',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_subdir('src/radioko', install_dir: pkgdatadir, exclude_directories: ['__pycache__'])
install_subdir('data/i18n', install_dir: pkgdatadir)
install_subdir('data/icons/hicolor/scalable/actions', install_dir: pkgdatadir / 'icons/hicolor/scalable')
install_data('data/style.css', install_dir: pkgdatadir)
install_data('data/@0@.desktop'.format(app_id), install_dir: datadir / 'applications')
install_data('data/@0@.metainfo.xml'.format(app_id), install_dir: datadir / 'metainfo')
install_data('data/icons/hicolor/scalable/apps/@0@.svg'.format(app_id), install_dir: datadir / 'icons/hicolor/scalable/apps')
install_data('LICENSE', install_dir: datadir / 'licenses' / app_id)

python = find_program('python3')
test('rules and search', python, args: ['-m', 'unittest', 'discover', '-s', meson.current_source_dir() / 'tests'],
  workdir: meson.current_source_dir())
desktop_validate = find_program('desktop-file-validate', required: false)
if desktop_validate.found()
  test('desktop file', desktop_validate, args: [meson.current_source_dir() / 'data' / app_id + '.desktop'])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('metainfo', appstreamcli, args: ['validate', '--no-net', '--explain', meson.current_source_dir() / 'data' / app_id + '.metainfo.xml'])
endif
