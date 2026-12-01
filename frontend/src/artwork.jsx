export function identity(v) {
  if (!v) return 'unselected';
  if (v.id === 'default') return v.url || v.name;
  return v.id.replace(/^(designed-|library-)/, '');
}

export function VoiceInitials({voice}) {
  const words = voice?.name?.match(/[\p{L}\p{N}]+/gu) || [];
  const initials = (words.length > 1 ? words[0][0] + words.at(-1)[0] : words[0]?.[0] || '–').toLocaleUpperCase();
  const tone = Array.from(voice?.name || '').reduce((hash, character) => (hash * 31 + character.codePointAt(0)) >>> 0, 0) % 8;
  return <span className="voice-initials" data-tone={tone} aria-hidden="true">{initials}</span>;
}
