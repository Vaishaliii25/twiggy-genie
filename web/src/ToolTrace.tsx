import type { ToolCall } from './types'

/** What Genie did, and what to say when Twiggy refused. The reply explains why. */
const STEPS: Record<string, [done: string, refused: string]> = {
  search_restaurants: ['Searched dishes', 'Couldn’t search'],
  get_menu: ['Read a menu', 'Couldn’t read that menu'],
  add_to_cart: ['Added to cart', 'Couldn’t add that dish'],
  update_cart_item: ['Updated the cart', 'Couldn’t change the cart'],
  view_cart: ['Checked the cart', 'Couldn’t check the cart'],
  preview_order: ['Previewed the order', 'Couldn’t preview the order'],
  place_order: ['Placed the order', 'Order not placed yet'],
  track_order: ['Checked your order', 'Couldn’t check your order'],
  cancel_order: ['Cancelled the order', 'Couldn’t cancel the order'],
  get_order_history: ['Looked at past orders', 'Couldn’t check past orders'],
  meal_planner: ['Planned the meal', 'Couldn’t plan the meal'],
}
const UNKNOWN = ['Took a step', 'Tried something that didn’t work']

export function ToolTrace({ tools }: { tools: ToolCall[] }) {
  if (!tools.length) return null
  return (
    <ul className="trace">
      {tools.map((tool) => (
        <li key={tool.id} className={tool.state}>
          <span>{(STEPS[tool.name] ?? UNKNOWN)[tool.state === 'refused' ? 1 : 0]}</span>
          {tool.state === 'running' ? <em>working…</em> : tool.note && <em>{tool.note}</em>}
        </li>
      ))}
    </ul>
  )
}
