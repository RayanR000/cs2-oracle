import { Link } from 'react-router-dom'
import { formatUsd, type ItemSummary } from '../data'
import { Change, ItemName, rarity, Thumb } from './ItemBits'

/** Three large skins, fanned; the one under the pointer comes forward. */
export function Showcase({ items }: { items: ItemSummary[] }) {
  return (
    <div className="showcase">
      {items.map((i) => (
        <Link key={i.id} to={`/item/${i.id}`} style={rarity(i.color)}>
          <Thumb src={i.img} color={i.color} />
          <ItemName name={i.name} />
          <span className="now-price">
            {formatUsd(i.current_price)} <Change v={i.c7} />
          </span>
          {i.range7 && (
            <span className="soon">
              In 7 days
              <b>
                {formatUsd(i.range7[0])} – {formatUsd(i.range7[1])}
              </b>
            </span>
          )}
        </Link>
      ))}
    </div>
  )
}
