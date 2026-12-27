import type { ToolCall } from './types'

const LABELS: Record<string, string> = {
  search_restaurants: 'Searched dishes',
  get_menu: 'Read a menu',
  add_to_cart: 'Added to cart',
  update_cart_item: 'Updated the cart',
  view_cart: 'Checked the cart',
  preview_order: 'Previewed the order',
  place_order: 'Placed the order',
  track_order: 'Checked your order',
  cancel_order: 'Cancelled the order',
  get_order_history: 'Looked at past orders',
  meal_planner: 'Planned the meal',
}

export function ToolTrace({ tools }: { tools: ToolCall[] }) {
  if (!tools.length) return null
  return (
    <ul className="trace">
      {tools.map((tool) => (
        <li key={tool.id} className={tool.state}>
          <details>
            <summary>
              <span>
                {tool.state === 'refused' ? `Tried: ${tool.name}` : (LABELS[tool.name] ?? tool.name)}
              </span>
              {tool.state === 'running' ? <em>working…</em> : tool.note && <em>{tool.note}</em>}
            </summary>
            <code>
              {tool.name}({JSON.stringify(given(tool.args))})
            </code>
          </details>
        </li>
      ))}
    </ul>
  )
}

function given(args: Record<string, unknown>) {
  return Object.fromEntries(Object.entries(args).filter(([, value]) => value !== null && value !== ''))
}
