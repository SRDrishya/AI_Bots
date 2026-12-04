const FEATURES = [
  { icon: '🧺', title: 'My recipes', accent: 'var(--curry-leaf)', status: 'Ready',
    text: 'Upload recipe notes, PDFs or photos and they are read and organised for you.' },
  { icon: '📖', title: 'Recipe finder', accent: 'var(--chilli)', status: 'Ready',
    text: 'Search by dish name, by the ingredients you have, or by an idea like "something for breakfast".' },
  { icon: '💬', title: 'Ask about a recipe', accent: 'var(--cinnamon)', status: 'Next up',
    text: 'Ask things like "what can I use instead of curd?" and get answers from your own recipes.' },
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
