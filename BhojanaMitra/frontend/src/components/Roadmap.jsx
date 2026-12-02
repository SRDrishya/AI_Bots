const FEATURES = [
  { icon: '🧺', title: 'My recipes', accent: 'var(--curry-leaf)', status: 'Ready',
    text: 'Drop recipe notes, PDFs or photos in the recipes folder and they are read and organised for you.' },
  { icon: '📖', title: 'Recipe finder', accent: 'var(--chilli)', status: 'Next up',
    text: 'Answers from your saved recipes, matched to the ingredients you have.' },
  { icon: '👩‍🍳', title: 'Cook along', accent: 'var(--saffron)', status: 'Later',
    text: 'One step at a time, so you can keep your hands on the pan, not the screen.' },
  { icon: '⏲️', title: 'Kitchen timers', accent: 'var(--turmeric)', status: 'Later',
    text: 'Timers started from the recipe steps, several at once, with a clear alert.' },
]

export default function Roadmap() {
  return (
    <>
      <h2 className="section-title" id="coming">What&apos;s cooking</h2>
      <section className="features">
        {FEATURES.map((feature) => (
          <article className="feature" key={feature.title} style={{ '--accent': feature.accent }}>
            <div className="icon">{feature.icon}</div>
            <h3>{feature.title}</h3>
            <p>{feature.text}</p>
            <span className={`tag ${feature.status === 'Later' ? 'later' : ''}`}>{feature.status}</span>
          </article>
        ))}
      </section>
    </>
  )
}
