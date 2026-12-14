export default function ModulePlaceholderPage({ title, phase, description }) {
  return (
    <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-8 max-w-2xl space-y-2">
      <span className="inline-block text-xs font-medium uppercase tracking-wider text-indigo-600 bg-indigo-50 px-2.5 py-1 rounded-full">
        {phase}
      </span>
      <h1 className="text-xl font-semibold text-slate-900 pt-1">{title}</h1>
      <p className="text-sm text-slate-600">{description}</p>
    </div>
  );
}
