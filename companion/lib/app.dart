import 'dart:io';
import 'dart:ui' show AppExitResponse;

import 'package:flutter/material.dart';
import 'package:local_auth/local_auth.dart';
import 'package:sqflite/sqflite.dart';

import 'core/finalizar_sesion.dart' show sesionEnCurso;
import 'data/audio_vault.dart';
import 'data/secure_store.dart';
import 'data/session_store.dart';
import 'data/patient_repository.dart';
import 'sync/api_client.dart';
import 'sync/sincronizar.dart';
import 'sync/sync_engine.dart';
import 'sync/tus_client.dart';
import 'ui/theme.dart';
import 'ui/patient_screen.dart';
import 'ui/consent_screen.dart';
import 'ui/recording_screen.dart';
import 'ui/summary_screen.dart';
import 'ui/sync_screen.dart';
import 'ui/settings_screen.dart';
import 'ui/estado_nube.dart';

/// Dependencias compartidas (v1: holder simple, sin DI framework).
class Deps {
  final Database db;
  late final SessionStore store;
  late final MockPatientRepository pacientes;
  final SecureStore secure = SecureStore();
  late final ApiClient api;
  late final SyncEngine sync;
  late final AudioVault vault;

  Deps({required this.db}) {
    store = SessionStore(db);
    pacientes = MockPatientRepository(db);
    api = ApiClient(secure: secure);
    vault = AudioVault(secure.audioKey);
    sync = SyncEngine(
      api: api,
      tus: TusClient(),
      store: store,
      leerToken: secure.readDeviceToken,
    );
  }
}

class CompanionApp extends StatelessWidget {
  final Database db;

  const CompanionApp({super.key, required this.db});

  @override
  Widget build(BuildContext context) {
    final deps = Deps(db: db);
    return ValueListenableBuilder<ThemeMode>(
      valueListenable: temaApp,
      builder: (_, modo, __) => MaterialApp(
        title: 'Vocalis Companion',
        theme: ClinicaTheme.light,
        darkTheme: ClinicaTheme.dark,
        themeMode: modo,
        home: PuertaAuth(deps: deps),
        debugShowCheckedModeBanner: false,
      ),
    );
  }
}

/// Puerta 1: PIN o biometría (si hay PIN configurado).
class PuertaAuth extends StatefulWidget {
  final Deps deps;
  const PuertaAuth({super.key, required this.deps});

  @override
  State<PuertaAuth> createState() => _PuertaAuthState();
}

class _PuertaAuthState extends State<PuertaAuth> {
  bool? _bloqueado;
  final _pin = TextEditingController();
  String? _error;

  @override
  void initState() {
    super.initState();
    widget.deps.secure.hasPin().then((h) => setState(() => _bloqueado = h));
  }

  Future<void> _bio() async {
    try {
      final ok = await LocalAuthentication().authenticate(
        localizedReason: 'Desbloquear Vocalis Companion',
        options: const AuthenticationOptions(biometricOnly: true),
      );
      if (ok && mounted) setState(() => _bloqueado = false);
    } catch (_) {
      setState(() => _error = 'Biometría no disponible, usá el PIN');
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_bloqueado == null) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (_bloqueado == false) return PuertaPairing(deps: widget.deps);
    return Scaffold(
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Text('Vocalis Companion', style: TextStyle(fontSize: 26, fontWeight: FontWeight.bold)),
            const SizedBox(height: 24),
            ElevatedButton.icon(
              onPressed: _bio,
              icon: const Icon(Icons.fingerprint),
              label: const Text('Desbloquear con biometría'),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _pin,
              obscureText: true,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'o PIN', border: OutlineInputBorder()),
            ),
            if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
            const SizedBox(height: 12),
            ElevatedButton(
              onPressed: () async {
                if (await widget.deps.secure.checkPin(_pin.text)) {
                  setState(() => _bloqueado = false);
                } else {
                  setState(() => _error = 'PIN incorrecto');
                }
              },
              child: const Text('Abrir con PIN'),
            ),
          ],),
        ),
      ),
    );
  }
}

/// Puerta 2: la app entra SIEMPRE, con o sin vinculación (offline-first).
/// Grabar, medir y ver el resumen no necesitan cuenta; vincular solo hace
/// falta para sincronizar y se hace desde Ajustes.
class PuertaPairing extends StatelessWidget {
  final Deps deps;
  const PuertaPairing({super.key, required this.deps});

  @override
  Widget build(BuildContext context) => HomeTabs(deps: deps);
}

class HomeTabs extends StatefulWidget {
  final Deps deps;
  const HomeTabs({super.key, required this.deps});

  @override
  State<HomeTabs> createState() => _HomeTabsState();
}

class _HomeTabsState extends State<HomeTabs> {
  int _i = 0;
  int _visitasSync = 0;
  int _visitasGrabar = 0;
  String? _pacienteId;
  bool _consent = false;

  VoidCallback? _apagarReintentos;
  AppLifecycleListener? _salida;

  @override
  void initState() {
    super.initState();
    // Al abrir: subir lo que haya quedado pendiente (sin tocar nada).
    sincronizarEnFondo(widget.deps);
    // Mientras la app está abierta: reintenta sola cada 3 min y apenas
    // vuelve internet (en Windows no hay tarea de fondo).
    _apagarReintentos = iniciarReintentosAutomaticos(widget.deps);
    // En la PC: avisar antes de cerrar la ventana si algo no llegó a la nube.
    if (Platform.isWindows) {
      _salida = AppLifecycleListener(onExitRequested: _alPedirSalir);
    }
  }

  @override
  void dispose() {
    _apagarReintentos?.call();
    _salida?.dispose();
    super.dispose();
  }

  Future<AppExitResponse> _alPedirSalir() async {
    final grabando = sesionEnCurso != null;
    final c = contarPendientes(await widget.deps.store.pendientes());
    final sinSubir = c.soloEquipo + c.accion;
    if (!grabando && sinSubir == 0) return AppExitResponse.exit;
    if (!mounted) return AppExitResponse.exit;
    final texto = grabando
        ? 'Estás grabando. Lo grabado hasta ahora queda guardado en esta compu, '
            'pero conviene detener la grabación antes de cerrar.'
        : '${sinSubir == 1 ? 'Hay 1 sesión guardada en esta compu que todavía no subió a Vocalis Lab.' : 'Hay $sinSubir sesiones guardadas en esta compu que todavía no subieron a Vocalis Lab.'} '
            'No se pierde: se sube la próxima vez que abras la app con internet.';
    final cerrar = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(grabando ? '¿Cerrar mientras grabás?' : '¿Cerrar con sesiones sin subir?'),
        content: Text(texto, style: const TextStyle(fontSize: 16)),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(grabando ? 'Volver a la grabación' : 'Esperar a que suba'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Cerrar igual'),
          ),
        ],
      ),
    );
    if (cerrar != true && !grabando) {
      sincronizarEnFondo(widget.deps);
      setState(() {
        _visitasSync++;
        _i = 1;
      });
    }
    return cerrar == true ? AppExitResponse.exit : AppExitResponse.cancel;
  }

  @override
  Widget build(BuildContext context) {
    final pantallas = [
      _FlujoGrabacion(
        deps: widget.deps,
        pacienteId: _pacienteId,
        onPaciente: (id) => setState(() => _pacienteId = id),
        consent: _consent,
        onConsent: (v) => setState(() => _consent = v),
        recarga: _visitasGrabar,
      ),
      // Key nueva en cada visita: recarga la cola como antes.
      SyncScreen(key: ValueKey(_visitasSync), deps: widget.deps),
      SettingsScreen(deps: widget.deps),
    ];
    return Scaffold(
      // IndexedStack: cambiar de pestaña NO desmonta la grabación en curso.
      body: SafeArea(
        child: Column(children: [
          EstadoNubeBanner(
            deps: widget.deps,
            onVerSincronizar: () => setState(() {
              _visitasSync++;
              _i = 1;
            }),
          ),
          Expanded(child: IndexedStack(index: _i, children: pantallas)),
        ],),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _i,
        onDestinationSelected: (v) => setState(() {
          if (v == 1) _visitasSync++;
          if (v == 0) _visitasGrabar++;
          _i = v;
        }),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.mic, size: 30), label: 'Grabar'),
          NavigationDestination(icon: Icon(Icons.cloud_upload, size: 30), label: 'Sincronizar'),
          NavigationDestination(icon: Icon(Icons.settings, size: 30), label: 'Ajustes'),
        ],
      ),
    );
  }
}

/// Flujo guiado: paciente → consentimiento → grabación.
class _FlujoGrabacion extends StatefulWidget {
  final Deps deps;
  final String? pacienteId;
  final ValueChanged<String?> onPaciente;
  final bool consent;
  final ValueChanged<bool> onConsent;
  final int recarga;

  const _FlujoGrabacion({
    required this.deps,
    required this.pacienteId,
    required this.onPaciente,
    required this.consent,
    required this.onConsent,
    this.recarga = 0,
  });

  @override
  State<_FlujoGrabacion> createState() => _FlujoGrabacionState();
}

class _FlujoGrabacionState extends State<_FlujoGrabacion> {
  int _paso = 0;
  String? _resumenId;

  @override
  Widget build(BuildContext context) {
    if (_resumenId != null) {
      return SummaryScreen(
        deps: widget.deps,
        deviceSessionId: _resumenId!,
        pacienteId: widget.pacienteId ?? '',
        onVolver: () => setState(() {
          _resumenId = null;
          _paso = 0;
          widget.onPaciente(null);
        }),
      );
    }
    if (widget.pacienteId == null) {
      return PatientScreen(deps: widget.deps, onSelect: widget.onPaciente, recarga: widget.recarga);
    }
    if (_paso == 0) {
      return ConsentScreen(
        deps: widget.deps,
        pacienteId: widget.pacienteId!,
        consent: widget.consent,
        onConsent: widget.onConsent,
        onSeguir: () => setState(() => _paso = 1),
        onCambiarPaciente: () => widget.onPaciente(null),
      );
    }
    return RecordingScreen(
      deps: widget.deps,
      pacienteId: widget.pacienteId!,
      consent: widget.consent,
      onTerminar: (dsid) => setState(() => _resumenId = dsid),
    );
  }
}
