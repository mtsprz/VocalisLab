import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:path/path.dart' as p;

import '../core/audio/compressor.dart';
import 'tus_client.dart';

/// Copia en la nube MIENTRAS se graba.
///
/// Cada bloque de 30 s que se cierra se comprime (m4a ~32 kbps, ≈120 KB) y se
/// sube a una carpeta de respaldo de Vocalis Lab. Si el teléfono o la compu se
/// pierden o se rompen antes de terminar la sesión, lo grabado hasta el último
/// bloque está en la nube y se puede bajar desde Vocalis Lab.
///
/// Nunca frena ni pone en riesgo la grabación: todo corre aparte, cualquier
/// error se ignora y el bloque queda pendiente para el próximo intento. Al
/// terminar la sesión sube el audio completo como siempre y el servidor borra
/// el respaldo.
class RespaldoNube {
  final String dsid;

  /// Datos mínimos para identificar la grabación (sin nombres).
  final Map<String, dynamic> meta;
  final String tmpDir;
  final Future<Map<String, dynamic>> Function(Map<String, dynamic> body) firmar;
  final TusGateway tus;
  final Future<String?> Function() leerToken;
  final AudioCompressor Function() compresor;
  final Future<bool> Function() puedeSubir;

  RespaldoNube({
    required this.dsid,
    required this.meta,
    required this.tmpDir,
    required this.firmar,
    required this.tus,
    required this.leerToken,
    required this.compresor,
    required this.puedeSubir,
  });

  final Map<int, String> _pendientes = {};
  final Set<int> _subidos = {};
  bool _metaSubida = false;
  bool _activo = true;
  bool _trabajando = false;

  /// Bloques que ya están en la nube.
  int get subidos => _subidos.length;

  /// Avisa que un bloque se cerró (llamado por la grabadora).
  void bloqueListo(String wavPath, int indice) {
    if (!_activo || _subidos.contains(indice)) return;
    _pendientes[indice] = wavPath;
    unawaited(_procesar());
  }

  /// Fin de la grabación: no se sube nada más (el audio completo sube aparte).
  void detener() {
    _activo = false;
    _pendientes.clear();
  }

  /// Para pruebas: espera a que termine la ronda en curso.
  Future<void> esperar() async {
    while (_trabajando) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
  }

  Future<void> _procesar() async {
    if (_trabajando) return;
    _trabajando = true;
    try {
      bool hayRed;
      try {
        hayRed = await puedeSubir();
      } catch (_) {
        hayRed = false;
      }
      if (!hayRed) return;
      // En orden; si uno falla se corta la ronda y queda para el próximo bloque.
      while (_activo && _pendientes.isNotEmpty) {
        final i = (_pendientes.keys.toList()..sort()).first;
        final wav = _pendientes[i]!;
        try {
          await _subirBloque(wav, i);
          _pendientes.remove(i);
          _subidos.add(i);
        } catch (_) {
          if (!File(wav).existsSync()) _pendientes.remove(i);
          break;
        }
      }
    } finally {
      _trabajando = false;
    }
  }

  Future<void> _subirBloque(String wav, int i) async {
    await Directory(tmpDir).create(recursive: true);
    final m4a = p.join(tmpDir, 'respaldo_b${i.toString().padLeft(4, '0')}.m4a');
    try {
      await compresor().compressToM4a(wavPath: wav, outPath: m4a, bitrateKbps: 32);
      if (!_activo) return;
      await _subirArchivo(File(m4a), pieza: i, mime: 'audio/mp4');
    } finally {
      try {
        File(m4a).deleteSync();
      } catch (_) {}
    }
    if (!_metaSubida && _activo) {
      final f = File(p.join(tmpDir, 'respaldo_meta.json'));
      try {
        await f.writeAsString(jsonEncode({...meta, 'device_session_id': dsid}), flush: true);
        await _subirArchivo(f, pieza: 'meta', mime: 'application/json');
        _metaSubida = true;
      } catch (_) {
        // Se reintenta con el próximo bloque.
      } finally {
        try {
          f.deleteSync();
        } catch (_) {}
      }
    }
  }

  Future<void> _subirArchivo(File f, {required Object pieza, required String mime}) async {
    final size = await f.length();
    final r = await firmar({
      'device_session_id': dsid,
      'pieza': pieza,
      'mime': mime,
      'size_bytes': size,
    });
    final url = '${r['upload_url'] ?? ''}';
    if (url.isEmpty) throw Exception('Sin URL de subida');
    String? loc;
    try {
      loc = await tus.create(url, size, p.basename(f.path), mime: mime);
    } on TusYaSubido {
      return; // ya estaba en la nube (reintento)
    }
    await tus.uploadFile(loc, f, bearerToken: await leerToken() ?? '');
  }
}

/// ¿Se puede subir ahora? Con conexión, y si el ajuste lo pide, solo por Wi-Fi.
Future<bool> hayRedParaRespaldo({required bool wifiOnly}) async {
  final r = await Connectivity().checkConnectivity();
  if (r.every((c) => c == ConnectivityResult.none)) return false;
  if (!wifiOnly) return true;
  return r.contains(ConnectivityResult.wifi) || r.contains(ConnectivityResult.ethernet);
}
