import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;

import '../config.dart';
import '../data/secure_store.dart';

/// Error tipado del backend `{ok:false}`.
class ApiException implements Exception {
  final int status;
  final String message;
  final Map<String, dynamic>? body;

  ApiException(this.status, this.message, [this.body]);

  /// 409 de sesión ya procesada: el servidor pide acción (consentimiento, etc.).
  bool get needsAction => status == 409;

  @override
  String toString() => 'ApiException($status): $message';
}

/// Contrato de red (inyectable para tests).
abstract class CompanionApi {
  Future<Map<String, dynamic>> health();
  Future<Map<String, dynamic>> pair(String code, String deviceName);
  Future<Map<String, dynamic>> postSessions(Map<String, dynamic> payload);
  Future<Map<String, dynamic>> postUploads(Map<String, dynamic> payload);
  Future<Map<String, dynamic>> confirmUpload(Map<String, dynamic> payload);
  Future<Map<String, dynamic>> getSession(String serverSessionId);
  Future<Map<String, dynamic>> getReferencias();
}

class ApiClient implements CompanionApi {
  final SecureStore secure;
  final http.Client _http;

  ApiClient({required this.secure, http.Client? httpClient})
      : _http = httpClient ?? http.Client();

  String get _base => '${AppConfig.backendBase}${AppConfig.apiPrefix}';

  Future<Map<String, String>> _headers({bool auth = true}) async {
    final h = {'Content-Type': 'application/json'};
    if (auth) {
      final t = await secure.readDeviceToken();
      if (t == null || t.isEmpty) {
        throw ApiException(401, 'Sin emparejar: ingresá el código en Ajustes');
      }
      h['Authorization'] = 'Bearer $t';
    }
    return h;
  }

  Future<Map<String, dynamic>> _post(
      String path, Map<String, dynamic> body, Duration timeout,) async {
    final r = await _http
        .post(Uri.parse('$_base$path'),
            headers: await _headers(), body: jsonEncode(body),)
        .timeout(timeout);
    return _decode(r);
  }

  Future<Map<String, dynamic>> _get(String path, Duration timeout) async {
    final r = await _http
        .get(Uri.parse('$_base$path'), headers: await _headers())
        .timeout(timeout);
    return _decode(r);
  }

  Map<String, dynamic> _decode(http.Response r) {
    dynamic d;
    try {
      d = jsonDecode(r.body);
    } catch (_) {
      d = {};
    }
    if (r.statusCode >= 200 && r.statusCode < 300) {
      return d is Map<String, dynamic> ? d : {'ok': true, 'data': d};
    }
    final msg = d is Map && d['error'] is String
        ? d['error'] as String
        : (d is Map && d['detail'] is String ? d['detail'] as String : 'Error ${r.statusCode}');
    throw ApiException(r.statusCode, msg, d is Map<String, dynamic> ? d : null);
  }

  @override
  Future<Map<String, dynamic>> health() async {
    final r = await _http
        .get(Uri.parse('$_base/health'))
        .timeout(const Duration(seconds: AppConfig.healthTimeoutSeconds));
    return _decode(r);
  }

  @override
  Future<Map<String, dynamic>> pair(String code, String deviceName) async {
    final r = await http
        .post(Uri.parse('$_base/pair'),
            headers: const {'Content-Type': 'application/json'},
            body: jsonEncode({'code': code.trim().toUpperCase(), 'device_name': deviceName}),)
        .timeout(const Duration(seconds: 75));
    return _decode(r);
  }

  @override
  Future<Map<String, dynamic>> postSessions(Map<String, dynamic> payload) =>
      _post('/sessions', payload, const Duration(seconds: 75));

  @override
  Future<Map<String, dynamic>> postUploads(Map<String, dynamic> payload) =>
      _post('/uploads', payload, const Duration(seconds: 75));

  @override
  Future<Map<String, dynamic>> confirmUpload(Map<String, dynamic> payload) =>
      _post('/uploads/confirm', payload, const Duration(seconds: 75));

  @override
  Future<Map<String, dynamic>> getSession(String serverSessionId) =>
      _get('/sessions/$serverSessionId', const Duration(seconds: 75));

  @override
  Future<Map<String, dynamic>> getReferencias() =>
      _get('/referencias', const Duration(seconds: 75));

  /// Firma la subida de un bloque (o los datos) de la copia en la nube que
  /// se hace mientras se graba.
  Future<Map<String, dynamic>> respaldoFirmar(Map<String, dynamic> payload) =>
      _post('/respaldo/firmar', payload, const Duration(seconds: 30));

  /// Crea la sesión de un audio importado (el servidor hace el análisis).
  Future<Map<String, dynamic>> crearImportacion(Map<String, dynamic> payload) =>
      _post('/importaciones', payload, const Duration(seconds: 75));

  /// Lista mínima de pacientes para la caché offline (requiere vinculación).
  Future<List<Map<String, dynamic>>> pacientes() async {
    final r = await _get('/pacientes', const Duration(seconds: 75));
    return [
      for (final p in (r['pacientes'] as List? ?? const []))
        Map<String, dynamic>.from(p as Map),
    ];
  }

  /// Turno clínico de este momento según la agenda de Vocalis (o null).
  Future<Map<String, dynamic>?> turnoActual() async {
    final r = await _get('/turno-actual', const Duration(seconds: 20));
    final t = r['turno'];
    return t is Map ? Map<String, dynamic>.from(t) : null;
  }

  /// Marca en la agenda que el paciente de ese turno no vino.
  Future<Map<String, dynamic>> marcarNoVino(String turnoId) =>
      _post('/turnos/$turnoId/no-vino', const {}, const Duration(seconds: 30));

  /// URL que abre el login de Google de la app; al terminar, el backend
  /// redirige a [returnTo] con `?code=` (o `?error=`).
  String googleStartUrl(String returnTo) =>
      '$_base/google/start?return_to=${Uri.encodeQueryComponent(returnTo)}';

  void close() => _http.close();
}
