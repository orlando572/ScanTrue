import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  presentAnalysis, presentDiscrepancy, presentQueue, presentTracking, presentVerification, readMost, readSplit, share, shortId,
} from '../src/lib/presentation.js';

const item = {
  id: '3f9a2c10-0000-4000-8000-000000000000',
  fecha: '2026-11-12T15:00:00Z',
  dominio: 'diario.pe',
  url: 'https://diario.pe/nota',
  fragmentos: ['Primer fragmento.', '  ', 'Segundo fragmento.'],
  fragmentos_total: 5,
  palabras: 1234,
  texto_recortado: true,
  probabilidad_falsa: 0.73,
  comparacion: 'discrepan',
  estado_blockchain: 'confirmado',
  resultados: {
    bilstm: { modelo: 'bilstm', estado: 'ok', clase: 'real', probabilidad_falsa: 0.4 },
    mbert: { modelo: 'mbert', estado: 'ok', clase: 'falsa', probabilidad_falsa: 0.8 },
  },
  verificacion_web: null,
};

test('presenta un análisis con fragmentos numerados y los tres criterios', () => {
  const view = presentAnalysis(item);
  assert.equal(view.code, '3F9A2C');
  assert.deepEqual(view.fragments.map((fragment) => fragment.number), ['01', '02']);
  assert.equal(view.hiddenFragments, 3);
  assert.equal(view.words, '1,234 palabras');
  assert.equal(view.truncated, true);
  assert.equal(view.level.value, 73);
  assert.equal(view.tone, 'high');
  assert.deepEqual(view.models.map((model) => [model.name, model.percentage, model.classification]),
    [['BiLSTM', '40 %', 'real'], ['BETO', '80 %', 'falsa']]);
  assert.equal(view.agreement.state, 'disagree');
  assert.equal(view.chain.state, 'ok');
  assert.equal(view.verification.state, 'none');
  assert.equal(view.verification.label, 'Sin verificar');
});

test('un análisis incompleto no inventa valores', () => {
  const view = presentAnalysis({ id: null, comparacion: 'no_disponible', resultados: { bilstm: { estado: 'ok', clase: 'real', probabilidad_falsa: 0.1 } } });
  assert.equal(view.level, null);
  assert.equal(view.tone, 'none');
  assert.equal(view.models[1].percentage, null);
  assert.equal(view.agreement.state, 'single');
  assert.equal(view.url, null);
  assert.equal(view.words, null);
  assert.equal(shortId(undefined), '——');
});

const DONE = {
  estado: 'completada',
  conclusion: 'falsa',
  resumen: ' Dos medios lo desmienten. ',
  fuentes: [
    { id: 1, titulo: 'RPP', url: 'https://rpp.pe/nota', dominio: 'rpp.pe', fecha: '2026-11-20', postura: 'desmiente' },
    { id: 2, titulo: 'Sin enlace seguro', url: 'javascript:alert(1)', postura: 'matiza' },
    { id: 3, titulo: 'Otra', postura: 'rara' },
    { titulo: '   ' },
  ],
  afirmaciones: [{ texto: 'se ignora' }],
};

test('los cuatro resultados se presentan con icono, palabra, tono y frase fija', () => {
  const views = ['verdadera', 'falsa', 'enganosa', 'no_comprobada']
    .map((conclusion) => presentVerification({ estado: 'completada', conclusion }));
  assert.deepEqual(views.map((view) => [view.label, view.icon, view.tone]), [
    ['Verdadera', 'check', 'very-low'], ['Falsa', 'cross', 'very-high'], ['Engañosa', 'alert', 'middle'], ['No se pudo comprobar', 'question', 'none'],
  ]);
  assert.ok(views.every((view) => view.state === 'done' && view.phrase));
  assert.equal(views[0].phrase, 'Fuentes confiables confirman lo principal de esta noticia.');
  assert.equal(views[3].phrase, 'Buscamos y no encontramos información suficiente. Esto no significa que sea falsa.');
});

test('los valores viejos de la conclusión se traducen', () => {
  const keys = ['respaldada', 'contradicha', 'fuera_de_contexto', 'evidencia_insuficiente']
    .map((conclusion) => presentVerification({ estado: 'completada', conclusion }).key);
  assert.deepEqual(keys, ['verdadera', 'falsa', 'enganosa', 'no_comprobada']);
});

test('pendiente, en proceso y fallida no son resultados', () => {
  const [pending, running, failed] = ['pendiente', 'en_proceso', 'fallida'].map((estado) => presentVerification({ estado, conclusion: 'verdadera' }));
  assert.equal(pending.label, 'Comprobando con fuentes…');
  assert.equal(running.label, 'Comprobando con fuentes…');
  assert.equal(failed.label, 'No pudimos comprobarlo ahora. Intentaremos después.');
  assert.deepEqual([pending.state, running.state, failed.state], ['working', 'working', 'failed']);
  assert.ok([pending, running, failed].every((view) => view.tone === null && view.key === null && view.phrase === null));
  assert.equal(presentVerification(null).state, 'none');
  assert.equal(presentVerification(null).label, 'Sin verificar');
});

test('un caso completado sin conclusión conocida no inventa una', () => {
  const view = presentVerification({ estado: 'completada', conclusion: 'otra' });
  assert.equal(view.state, 'working');
  assert.equal(view.tone, null);
});

test('la explicación es el resumen y las afirmaciones antiguas se ignoran', () => {
  const view = presentVerification(DONE);
  assert.equal(view.explanation, 'Dos medios lo desmienten.');
  assert.equal('claims' in view, false);
});

test('las fuentes llevan dominio, fecha y postura, y solo enlazan direcciones http', () => {
  const view = presentVerification(DONE);
  assert.deepEqual(view.sources.map((source) => source.text), ['RPP', 'Sin enlace seguro', 'Otra']);
  const [rpp, unsafe, other] = view.sources;
  assert.equal(rpp.url, 'https://rpp.pe/nota');
  assert.equal(rpp.domain, 'rpp.pe');
  assert.match(rpp.date, /20/);
  assert.deepEqual(rpp.stance, { key: 'desmiente', label: 'Desmiente' });
  assert.equal(unsafe.url, null);
  assert.equal(unsafe.stance.label, 'Matiza');
  assert.equal(other.stance, null);
});

test('las fuentes nuevas se agrupan y llevan tipo y origen', () => {
  const view = presentVerification({
    estado: 'completada', conclusion: 'verdadera',
    fuentes: [
      { id: 1, titulo: 'Verif', url: 'https://v.example/a', tipo: 'verificador', origen: 'factcheck', postura: 'confirma', original: false },
      { id: 2, titulo: 'Otra', url: 'https://m.example/b', tipo: 'medio', origen: 'busqueda', postura: 'no_relacionada' },
      { id: 3, titulo: 'La nota', url: 'https://n.example/c', tipo: 'medio', postura: 'confirma', original: true },
      { id: 4, titulo: 'Oficial', tipo: 'raro', postura: 'matiza' },
    ],
  });
  assert.deepEqual(view.groups.decisive.map((s) => s.id), [1, 4]);
  assert.deepEqual(view.groups.unrelated.map((s) => s.id), [2]);
  assert.deepEqual(view.groups.original.map((s) => s.id), [3]);
  assert.deepEqual(view.groups.decisive[0].type, { key: 'verificador', label: 'Verificador' });
  assert.equal(view.groups.decisive[0].factcheck, true);
  assert.equal(view.groups.decisive[1].type, null);
  assert.equal(view.groups.unrelated[0].stance.label, 'No relacionada');
  assert.equal(view.sources.length, 4);
});

test('los registros viejos sin tipo ni original quedan en «usadas para decidir»', () => {
  const view = presentVerification(DONE);
  assert.equal(view.groups.decisive.length, 3);
  assert.equal(view.groups.unrelated.length, 0);
  assert.equal(view.groups.original.length, 0);
  assert.ok(view.sources.every((s) => s.type === null && s.factcheck === false && s.original === false));
});

test('la línea de discrepancia solo sale cuando las fuentes contradicen a los modelos', () => {
  const analysis = (probabilidad, conclusion, estado = 'completada') => presentAnalysis({
    ...item, probabilidad_falsa: probabilidad, verificacion_web: { estado, conclusion },
  });
  assert.match(presentDiscrepancy(analysis(0.85, 'verdadera')), /se parece a la de noticias falsas/);
  assert.match(presentDiscrepancy(analysis(0.7, 'respaldada')), /las fuentes la confirman/);
  assert.match(presentDiscrepancy(analysis(0.1, 'falsa')), /escrita como una noticia real/);
  assert.equal(presentDiscrepancy(analysis(0.85, 'falsa')), null);
  assert.equal(presentDiscrepancy(analysis(0.5, 'verdadera')), null);
  assert.equal(presentDiscrepancy(analysis(0.85, 'enganosa')), null);
  assert.equal(presentDiscrepancy(analysis(0.85, 'verdadera', 'en_proceso')), null);
  assert.equal(presentDiscrepancy(presentAnalysis(item)), null);
});

test('el seguimiento explica la falla y dice cuándo se puede reintentar', () => {
  const failed = presentTracking({ estado: 'fallida' }, {
    intentos: 3, ultimo_error: 'llm_no_disponible', version_prompts: 'extraccion-v1',
    iniciado_en: '2026-11-15T10:00:00Z', terminado_en: '2026-11-15T10:00:42Z',
  });
  assert.equal(failed.attempts, 3);
  assert.equal(failed.reason, 'El servidor del verificador no respondió');
  assert.equal(failed.seconds, 42);
  assert.equal(failed.canRetry, true);
  const waiting = presentTracking({ estado: 'pendiente' }, { intentos: 1, proximo_intento: '2026-11-15T10:05:00Z' });
  assert.ok(waiting.next);
  assert.equal(waiting.canRetry, true);
  assert.equal(presentTracking({ estado: 'completada' }, { intentos: 1, copiada_de: 'x' }).canRetry, false);
  assert.equal(presentTracking({ estado: 'en_proceso' }, {}).canRetry, false);
  assert.equal(presentTracking({ estado: 'fallida' }, { ultimo_error: 'algo_nuevo' }).reason, 'algo_nuevo');
  assert.equal(presentTracking(null, null), null);
});

test('el tablero resume el trabajador, el LLM y la cola', () => {
  const on = presentQueue({ habilitada: true, en_pausa: false, llm: { configurado: true, disponible: true }, pendientes: 2, en_proceso: 1, duracion_media_segundos: 33.4 });
  assert.deepEqual([on.worker.state, on.llm.state, on.average, on.waiting], ['running', 'ok', '33 s', 3]);
  const paused = presentQueue({ habilitada: true, en_pausa: true, llm: { configurado: true, disponible: false } });
  assert.deepEqual([paused.worker.label, paused.llm.label, paused.average], ['En pausa', 'No responde', '—']);
  const off = presentQueue({ habilitada: false, llm: { configurado: false, disponible: false } });
  assert.deepEqual([off.worker.state, off.llm.label], ['off', 'Sin configurar']);
  assert.equal(presentQueue(null).worker.state, 'off');
});

test('separa lo que leyó un modelo del resto del fragmento', () => {
  assert.deepEqual(readSplit('uno dos tres', 'uno dos'), { read: 'uno dos', rest: ' tres' });
  // No es prefijo y hubo corte: lo leído termina donde terminan sus últimas palabras.
  assert.deepEqual(
    readSplit('Según Gestión, uno dos tres cuatro cinco seis siete', 'uno dos tres cuatro cinco'),
    { read: 'Según Gestión, uno dos tres cuatro cinco', rest: ' seis siete', cleaned: true },
  );
  // Es prefijo: igual que antes, sin aviso.
  assert.deepEqual(
    readSplit('uno dos tres cuatro cinco https://x.pe', 'uno dos tres cuatro cinco'),
    { read: 'uno dos tres cuatro cinco', rest: ' https://x.pe' },
  );
  // No es prefijo y leyó todo.
  assert.deepEqual(
    readSplit('Según Gestión, uno dos tres cuatro cinco', 'uno dos tres cuatro cinco'),
    { read: 'Según Gestión, uno dos tres cuatro cinco', rest: '', cleaned: true },
  );
  // No se encuentra.
  assert.deepEqual(readSplit('uno dos', 'otro texto'), { read: 'otro texto', rest: '', cleaned: true });
  assert.deepEqual(readSplit('uno dos tres', 'a b c d e'), { read: 'a b c d e', rest: '', cleaned: true });
  assert.equal(readSplit('uno dos', null), null);
  assert.equal(share(1, 3), 33);
  assert.equal(share(1, 0), 0);
});

test('presentComprobacion muestra los cuatro estados con su fecha', async () => {
  const { presentComprobacion } = await import('../src/lib/presentation.js');
  const fecha = '2026-11-28T15:04:05Z';
  const llm = presentComprobacion({ estado: 'comprobada_llm', fecha });
  assert.equal(llm.label, 'Verificada');
  assert.equal(llm.tone, 'ok');
  assert.ok(llm.date);
  assert.equal(llm.text, `Verificada · ${llm.date}`);
  const admin = presentComprobacion({ estado: 'comprobada_admin', fecha });
  assert.equal(admin.text, `Verificada por el equipo · ${admin.date}`);
  assert.equal(presentComprobacion({ estado: 'pendiente', fecha: null }).text, 'Pendiente de verificar');
  const fail = presentComprobacion({ estado: 'no_comprobada', fecha: null });
  assert.equal(fail.text, 'No se pudo comprobar');
  assert.equal(fail.date, null);
});

test('presentComprobacion devuelve null si el campo falta o es desconocido', async () => {
  const { presentComprobacion } = await import('../src/lib/presentation.js');
  for (const value of [undefined, null, {}, { estado: 'otro' }]) assert.equal(presentComprobacion(value), null);
  assert.equal(presentComprobacion({ estado: 'comprobada_llm', fecha: null }).text, 'Verificada');
});

test('el verificador se llama «Verificación en fuentes» y ningún texto de presentación dice LLM', async () => {
  const { CRITERIA, presentComprobacion } = await import('../src/lib/presentation.js');
  assert.equal(CRITERIA.web.name, 'Verificación en fuentes');
  const visible = [
    CRITERIA.web.name, CRITERIA.web.role,
    ...['pendiente', 'comprobada_llm', 'comprobada_admin', 'no_comprobada'].map((estado) => presentComprobacion({ estado, fecha: null }).text),
  ];
  visible.forEach((value) => assert.doesNotMatch(value, /LLM/));
});

test('modelLabel dice solo «Falsa» o «Verdadera»', async () => {
  const { modelLabel } = await import('../src/lib/presentation.js');
  assert.equal(modelLabel('falsa'), 'Falsa');
  assert.equal(modelLabel('real'), 'Verdadera');
  assert.equal(modelLabel('verdadera'), 'Verdadera');
  assert.equal(modelLabel(null), null);
  assert.equal(modelLabel(undefined), null);
});

test('readMost toma como leído lo del modelo que más lee', () => {
  const original = 'Uno dos tres cuatro cinco seis siete ocho nueve diez.';
  const outputs = {
    bilstm: { texto_modelo: 'Uno dos tres cuatro' },
    mbert: { texto_modelo: 'Uno dos tres cuatro cinco seis' },
  };
  assert.deepEqual(readMost(original, outputs), { read: 'Uno dos tres cuatro cinco seis', rest: ' siete ocho nueve diez.' });
  assert.equal(readMost(original, {}), null);
  assert.equal(readMost(original, undefined), null);
  assert.equal(readMost(original, { mbert: { texto_modelo: null } }), null);
});

test('readMost no deja nada en gris si un modelo leyó todo', () => {
  const original = 'Texto corto y completo.';
  assert.equal(readMost(original, { mbert: { texto_modelo: original } }).rest, '');
});
