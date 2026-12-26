import React, { useState, useEffect } from 'react';
import {
  LayoutDashboard, Calendar, Users, FileText, Mic, BarChart3, Music,
  Stethoscope, Activity, ChevronRight, Menu, X, Sun, Moon, Sparkles, LogOut,
  AudioWaveform, Video, ClipboardList, Dumbbell, MicVocal, ScanLine, FileSignature
} from 'lucide-react';
import { AuthProvider, useAuth } from './AuthContext';
import LoginScreen from './LoginScreen';
import { ClinicalProvider, useClinical } from './ClinicalContext';
import ClinicalStepper from './ClinicalStepper';
import DashboardModule from './DashboardModule';
import AgendaView from './agenda/AgendaView';
import PacientesModule from './PacientesModule';
import AnamnesisModule from './AnamnesisModule';
import EscalasModule from './EscalasModule';
import FichaIntegralModule from './ficha/FichaIntegralModule';
import AnalisisModule from './AnalisisModule';
import InformesExternosModule from './InformesExternosModule';
import InformesRedaccionModule from './InformesRedaccionModule';
import CuadernilloModule from './CuadernilloModule';
import PitchMeterModule from './PitchMeterModule';
import SalaVirtualModule from './sala/SalaVirtualModule';
import RecomendacionIAModule from './RecomendacionIAModule';
import VideoconferenciaModule from './VideoconferenciaModule';
import CloudflareImageGenerator from './CloudflareImageGenerator';
import SesionesVozModule from './SesionesVozModule';
import GrabadorEmergencia from './GrabadorEmergencia';
import PracticaModule from './practica/PracticaModule';
import CantoModule from './canto/CantoModule';
import AvisoPacienteAhora from './AvisoPacienteAhora';
import { cantidadDeBorradores, borrarTodosLosBorradores } from '../utils/borradorAnamnesis';

type ActiveModule = 'dashboard' | 'agenda' | 'pacientes' | 'ficha' | 'sala' | 'anamnesis' | 'escalas' | 'analisis' | 'informes' | 'redactar' | 'recomendacion' | 'pitch' | 'cuadernillo' | 'videoconferencia' | 'imagenes' | 'sesiones' | 'grabador' | 'practica' | 'canto';

const NAV_ITEMS: { id: ActiveModule; label: string; icon: React.ReactNode }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={20} /> },
  { id: 'agenda', label: 'Agenda & Citas', icon: <Calendar size={20} /> },
  { id: 'pacientes', label: 'Pacientes', icon: <Users size={20} /> },
  { id: 'ficha', label: 'Ficha integral', icon: <ClipboardList size={20} /> },
  { id: 'anamnesis', label: 'Anamnesis', icon: <Mic size={20} /> },
  { id: 'escalas', label: 'Riesgo & Escalas', icon: <BarChart3 size={20} /> },
  { id: 'analisis', label: 'Análisis Praat', icon: <Activity size={20} /> },
  { id: 'informes', label: 'Informes externos', icon: <ScanLine size={20} /> },
  { id: 'redactar', label: 'Redactar informes', icon: <FileSignature size={20} /> },
  { id: 'sesiones', label: 'Voz y sesiones', icon: <AudioWaveform size={20} /> },
  { id: 'grabador', label: 'Grabar / subir audio', icon: <Mic size={20} /> },
  { id: 'recomendacion', label: 'Motor Terapéutico', icon: <Sparkles size={20} /> },
  { id: 'pitch', label: 'Pitch Meter', icon: <Music size={20} /> },
  { id: 'sala', label: 'Sala virtual', icon: <Video size={20} /> },
  { id: 'cuadernillo', label: 'Cuadernillo', icon: <FileText size={20} /> },
  { id: 'practica', label: 'Práctica en casa', icon: <Dumbbell size={20} /> },
  { id: 'imagenes', label: 'Generador Imagen', icon: <Sparkles size={20} /> },
  // Canto va aparte de lo clínico: alumnos, clases y herramientas propias.
  { id: 'canto', label: 'Canto (alumnos)', icon: <MicVocal size={20} /> },
];

// Secciones del menú, cada una con su color, para ubicarse de un vistazo.
const SECCIONES: { titulo: string; color: string; ids: ActiveModule[] }[] = [
  { titulo: 'Día a día', color: 'text-sky-600 dark:text-sky-300', ids: ['dashboard', 'agenda', 'pacientes', 'ficha'] },
  { titulo: 'Evaluación', color: 'text-teal-600 dark:text-teal-300', ids: ['anamnesis', 'escalas', 'analisis', 'informes', 'redactar', 'sesiones', 'grabador'] },
  { titulo: 'Tratamiento', color: 'text-amber-600 dark:text-amber-300', ids: ['recomendacion', 'pitch', 'sala', 'cuadernillo', 'practica'] },
  { titulo: 'Extras', color: 'text-violet-600 dark:text-violet-300', ids: ['imagenes'] },
  { titulo: 'Clases de canto', color: 'text-pink-600 dark:text-pink-300', ids: ['canto'] },
];

function AppInner() {
  const { user, logout } = useAuth();
  const clinical = useClinical();
  const [activeModule, setActiveModule] = useState<ActiveModule>('dashboard');
  const [origenPractica, setOrigenPractica] = useState<string | undefined>(undefined);
  // En móvil el sidebar arranca cerrado (overlay); en PC arranca abierto
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(
    () => typeof window === 'undefined' || window.innerWidth >= 768
  );
  const [selectedPacienteId, setSelectedPacienteId] = useState<string | null>(null);
  const [initialExerciseIds, setInitialExerciseIds] = useState<string[]>([]);
  const [videoconfTurno, setVideoconfTurno] = useState<any | null>(null);

  // Restaurar último paciente tras refresh e hidratar desde backend.
  // Deep-link (Telegram): /?paciente=<id> abre directo en Voz y sesiones.
  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const deep = params.get('paciente');
      if (deep) {
        setSelectedPacienteId(deep);
        clinical.cargarPaciente(deep).catch(() => {});
        setActiveModule('sesiones');
        window.history.replaceState({}, '', window.location.pathname);
        return;
      }
      const lastId = localStorage.getItem('vocalislab_last_paciente');
      if (lastId && !selectedPacienteId) {
        setSelectedPacienteId(lastId);
        clinical.cargarPaciente(lastId).catch(() => {});
      }
    } catch {}
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const saved = localStorage.getItem('theme');
    if (saved === 'light' || saved === 'dark') return saved;
    return 'dark';
  });

  useEffect(() => {
    const root = window.document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    localStorage.setItem('theme', theme);
  }, [theme]);

  // Al navegar en móvil, cerrar el sidebar automáticamente
  useEffect(() => {
    if (typeof window !== 'undefined' && window.innerWidth < 768) {
      setSidebarOpen(false);
    }
  }, [activeModule]);

  const toggleTheme = () => {
    setTheme(prev => prev === 'light' ? 'dark' : 'light');
  };

  const renderModule = () => {
    switch (activeModule) {
      case 'dashboard':
        return <DashboardModule onNavigate={setActiveModule} onSelectPaciente={setSelectedPacienteId} />;
      case 'agenda':
        return <AgendaView onNavigate={(m, pid) => { if (pid) setSelectedPacienteId(pid); setActiveModule(m as ActiveModule); }} onSelectPaciente={(id) => { setSelectedPacienteId(id); setActiveModule('anamnesis'); }} onVideoconferencia={(turno) => { if (turno?.paciente_id) setSelectedPacienteId(turno.paciente_id); setVideoconfTurno(turno); setActiveModule('videoconferencia'); }} />;
      case 'pacientes':
        return <PacientesModule onSelectPaciente={(id) => { setSelectedPacienteId(id); setActiveModule('anamnesis'); }} />;
      case 'anamnesis':
        return <AnamnesisModule pacienteId={selectedPacienteId} />;
      case 'ficha':
        return <FichaIntegralModule pacienteId={selectedPacienteId} />;
      case 'escalas':
        return <EscalasModule pacienteId={selectedPacienteId} />;
      case 'analisis':
        return <AnalisisModule pacienteId={selectedPacienteId} />;
      case 'informes':
        return <InformesExternosModule pacienteId={selectedPacienteId} />;
      case 'redactar':
        return <InformesRedaccionModule pacienteId={selectedPacienteId} />;
      case 'sesiones':
        return <SesionesVozModule pacienteId={selectedPacienteId} />;
      case 'grabador':
        return <GrabadorEmergencia />;
      case 'recomendacion':
        return (
          <RecomendacionIAModule
            pacienteId={selectedPacienteId}
            onTransferToCuadernillo={(exIds) => {
              setInitialExerciseIds(exIds);
              setActiveModule('cuadernillo');
            }}
          />
        );
      case 'sala':
        return <SalaVirtualModule />;
      case 'pitch':
        return <PitchMeterModule />;
      case 'cuadernillo':
        return <CuadernilloModule pacienteId={selectedPacienteId} initialExerciseIds={initialExerciseIds}
          onArmarPractica={(origen) => { setOrigenPractica(origen); setActiveModule('practica'); }} />;
      case 'practica':
        return <PracticaModule pacienteId={selectedPacienteId || ''} origenInicial={origenPractica} />;
      case 'imagenes':
        return <CloudflareImageGenerator />;
      case 'canto':
        return <CantoModule alumnoInicial={selectedPacienteId} />;
      case 'videoconferencia':
        return videoconfTurno ? (
          <VideoconferenciaModule
            turno={videoconfTurno}
            onNavigate={(m, pid) => { if (pid) setSelectedPacienteId(pid); setActiveModule(m as ActiveModule); }}
            onVolver={() => setActiveModule('agenda')}
            onEnviarCuadernillo={(ids) => { setInitialExerciseIds(ids); setActiveModule('cuadernillo'); }}
          />
        ) : (
          <DashboardModule onNavigate={setActiveModule} onSelectPaciente={setSelectedPacienteId} />
        );
      default:
        return <DashboardModule onNavigate={setActiveModule} onSelectPaciente={setSelectedPacienteId} />;
    }
  };

  return (
    <div className="flex h-dvh bg-slate-50 dark:bg-[#0b0f19] text-slate-800 dark:text-slate-100 overflow-hidden transition-colors duration-200">
      {sidebarOpen && (
        <>
          {/* Backdrop solo en móvil (sidebar overlay) */}
          <div
            className="fixed inset-0 bg-black/50 z-20 md:hidden"
            onClick={() => setSidebarOpen(false)}
          />
          <aside className="fixed md:static inset-y-0 left-0 w-64 max-w-[85vw] bg-white dark:bg-[#111827] border-r border-gray-200 dark:border-gray-800 flex flex-col shadow-xl md:shadow-sm flex-shrink-0 z-30 transition-colors duration-200">
          <div className="p-4 border-b border-gray-100 dark:border-gray-800">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 bg-gradient-to-br from-indigo-500 to-purple-600 rounded-lg flex items-center justify-center shadow-lg shadow-indigo-500/30">
                <Stethoscope size={18} className="text-white" />
              </div>
              <div>
                <h1 className="text-sm font-bold text-gray-900 dark:text-white">Consultorio de Voz</h1>
                <p className="text-[10px] text-gray-500 dark:text-gray-400 font-semibold tracking-wider uppercase">Matías Pérez · Fonoaudiólogo</p>
              </div>
            </div>
          </div>
          <nav className="flex-1 p-2 space-y-1 overflow-y-auto">
            {/* Dentro de la app (Android/Windows): entra a Companion, que graba sin internet. */}
            {(window as any).__vocalisApp && (
              <button
                onClick={() => (window as any).flutter_inappwebview?.callHandler('companion')}
                className="w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-bold bg-emerald-600 hover:bg-emerald-700 text-white"
              >
                <Mic size={20} /> Grabar sesión (Companion)
              </button>
            )}
            {NAV_ITEMS.map((item) => {
              const seccion = SECCIONES.find(sec => sec.ids[0] === item.id);
              return (
              <React.Fragment key={item.id}>
              {seccion && (
                <p className={`pt-3 pb-1 px-3 text-[11px] font-bold uppercase tracking-widest ${seccion.color} ${item.id === 'dashboard' ? '' : 'mt-1 border-t border-gray-100 dark:border-white/5'}`}>
                  {seccion.titulo}
                </p>
              )}
              <button
                onClick={() => { setOrigenPractica(undefined); setActiveModule(item.id); }}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${
                  activeModule === item.id
                    ? 'bg-indigo-50 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-400 shadow-sm'
                    : 'text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-800/50 hover:text-gray-900 dark:hover:text-white'
                }`}
              >
                <span className={activeModule === item.id ? 'text-indigo-600 dark:text-indigo-400' : 'text-gray-400 dark:text-gray-500'}>
                  {item.icon}
                </span>
                {item.label}
                {activeModule === item.id && <ChevronRight size={16} className="ml-auto text-indigo-400 dark:text-indigo-400" />}
              </button>
              </React.Fragment>
              );
            })}
          </nav>
          <div className="p-3 border-t border-gray-100 dark:border-gray-800">
            <p className="text-[10px] text-gray-400 dark:text-gray-500 text-center font-medium">v2.1 — Plataforma Clínica</p>
          </div>
        </aside>
        </>
      )}
      <main className="flex-1 flex flex-col overflow-hidden min-w-0">
        <header className="bg-white dark:bg-[#111827] border-b border-gray-200 dark:border-gray-800 px-3 sm:px-4 py-2 flex items-center justify-between gap-2 flex-shrink-0 transition-colors duration-200">
          <div className="flex items-center gap-2 sm:gap-4 min-w-0 flex-1">
            <button onClick={() => setSidebarOpen(!sidebarOpen)} className="p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800 text-gray-500 dark:text-gray-400 shrink-0">
              {sidebarOpen ? <X size={18} /> : <Menu size={18} />}
            </button>
            <div className="min-w-0 flex-1 overflow-hidden">
              <ClinicalStepper activeModule={activeModule} onNavigate={setActiveModule as any} />
            </div>
          </div>
          <div className="flex items-center gap-3">
            {user && (
              <div className="flex items-center gap-2">
                {user.picture && (
                  <img src={user.picture} alt={user.name} className="w-7 h-7 rounded-full border border-gray-200 dark:border-gray-700" />
                )}
                <span className="text-xs font-medium text-gray-600 dark:text-gray-400 hidden md:inline">{user.name}</span>
              </div>
            )}
            <button
              onClick={toggleTheme}
              className="p-2 rounded-lg bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 hover:bg-gray-100 dark:hover:bg-gray-700/80 text-gray-700 dark:text-gray-300 transition-all"
              title={theme === 'light' ? 'Activar modo oscuro' : 'Activar modo claro'}
            >
              {theme === 'light' ? <Moon size={18} /> : <Sun size={18} />}
            </button>
            <button
              onClick={() => {
                const n = cantidadDeBorradores();
                if (n > 0 && !window.confirm(
                  n === 1
                    ? 'Hay 1 anamnesis escrita en este navegador que todavía no se guardó en la historia clínica. Si cerrás sesión se borra. ¿Cerrar igual?'
                    : `Hay ${n} anamnesis escritas en este navegador que todavía no se guardaron en la historia clínica. Si cerrás sesión se borran. ¿Cerrar igual?`
                )) return;
                borrarTodosLosBorradores();
                logout();
              }}
              className="p-2 rounded-lg bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 hover:bg-gray-100 dark:hover:bg-gray-700/80 text-gray-700 dark:text-gray-300 transition-all"
              title="Cerrar sesión"
            >
              <LogOut size={18} />
            </button>
          </div>
        </header>
        <div className="flex-1 overflow-y-auto p-3 sm:p-4 md:p-6 bg-slate-50 dark:bg-[#0b0f19] transition-colors duration-200">
          {renderModule()}
        </div>
      </main>
      <AvisoPacienteAhora
        onFicha={(pid) => { setSelectedPacienteId(pid); clinical.cargarPaciente(pid).catch(() => {}); setActiveModule('ficha'); }}
        onGrabar={(pid) => { setSelectedPacienteId(pid); clinical.cargarPaciente(pid).catch(() => {}); setActiveModule('grabador'); }}
      />
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AuthGate />
    </AuthProvider>
  );
}

function AuthGate() {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen bg-[#0b0f19] flex items-center justify-center">
        <div className="w-8 h-8 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }
  if (!user) return <LoginScreen />;
  return (
    <ClinicalProvider>
      <AppInner />
    </ClinicalProvider>
  );
}
