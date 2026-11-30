import { Fragments } from './Analysis.jsx';
import { readMost } from '../lib/presentation.js';

// Texto de la noticia con lo que los modelos no leyeron en gris. Se toma como leído lo del modelo que más
// lee (`outputs`: resultados por modelo, con `texto_modelo`). Si leyeron todo, o no hay texto de modelo,
// se muestran los fragmentos como siempre.
export default function ReadText({ original, outputs, fragments, hidden = 0 }) {
  const split = readMost(original, outputs);
  if (!split?.rest.trim()) return <Fragments fragments={fragments} hidden={hidden} />;
  return (
    <>
      <p className="read-all">{split.read}<span className="rest">{split.rest}</span></p>
      <p className="label read-note">En gris: lo que los modelos no leyeron.</p>
    </>
  );
}
