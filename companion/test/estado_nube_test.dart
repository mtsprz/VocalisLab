import 'package:flutter_test/flutter_test.dart';
import 'package:vocalis_companion/ui/estado_nube.dart';

void main() {
  test('cuenta lo que está solo en el equipo, procesando o esperando acción', () {
    final c = contarPendientes([
      {'status': 'queued'},
      {'status': 'error', 'error_detail': 'SocketException'},
      {'status': 'uploading'},
      {'status': 'watching'},
      {'status': 'error', 'error_detail': 'ACCION_REQUERIDA: consentimiento'},
    ]);
    expect(c.soloEquipo, 3);
    expect(c.procesando, 1);
    expect(c.accion, 1);
  });

  test('estados en palabras del consultorio', () {
    expect(estadoLegible('queued'), contains('Guardada en este equipo'));
    expect(estadoLegible('synced'), 'Lista en Vocalis Lab');
    expect(estadoLegible('error', error: 'ACCION_REQUERIDA: x'), contains('hagas algo'));
    expect(estadoLegible('error', error: 'timeout'), contains('se reintenta sola'));
  });
}
