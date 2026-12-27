const short = (link) => link.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '')

// Only what somebody has filled in.
export default function Contact({ details, email }) {
  const rows = [
    ['E-mail', email && <a href={`mailto:${email}`}>{email}</a>],
    ['Phone', details.phone && <a href={`tel:${details.phone.replace(/[^+\d]/g, '')}`}>{details.phone}</a>],
    ['City', details.city],
    ...[['Website', details.website], ['GitHub', details.github], ['LinkedIn', details.linkedin]]
      .map(([name, link]) => [name, link && <a href={link} target="_blank" rel="noopener noreferrer">{short(link)}</a>]),
  ].filter(([, value]) => value)
  if (!rows.length && !details.headline) return null
  return (
    <div className="contact">
      {details.headline && <p>{details.headline}</p>}
      <dl>{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </div>
  )
}
