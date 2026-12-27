export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg'

export interface Profile {
  user_id: string
  name: string
  email: string | null
  city: string
  address: string
  diet: Diet
  allergens: string[]
  budget: number | null
}

export interface CartLine {
  dish_id: string
  restaurant_id: string
  name: string
  unit_price: number
  quantity: number
  line_total: number
  spice_level: number
}

export interface Cart {
  restaurant_id: string | null
  restaurant_name: string | null
  items: CartLine[]
  total: number
  eta_minutes: number | null
  /** Filled only when a shared cart has several restaurants. */
  outlets: Outlet[]
  warnings: string[]
}

export interface Outlet {
  restaurant_id: string
  restaurant_name: string
  total: number
  eta_minutes: number
}

export interface Preview {
  confirmation_id: string
  cart: Cart
  delivery_address: string
  needs_second_confirmation: boolean
}

export type Status =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED'

export interface Order {
  order_id: string
  status: Status
  restaurant_name: string
  items: CartLine[]
  total: number
  placed_at: number
  eta_minutes: number
  can_cancel: boolean
  history: { status: Status; at: number }[]
  also_placed: { order_id: string }[]
}

export interface Dish {
  dish_id: string
  name: string
  price: number
  veg_type: 'veg' | 'egg' | 'nonveg'
  spice_level: number
  allergens: string[]
  rating: number
  eta_minutes: number
}

export interface MenuDish extends Dish {
  can_order: boolean
}

export interface Restaurant {
  restaurant_id: string
  name: string
  city: string
  cuisine: string
  rating: number
  is_open: boolean
  open_hours: string
  distance_km: number
}

export interface RestaurantHit extends Restaurant {
  dishes: Dish[]
}

export interface Menu {
  restaurant: Restaurant
  dishes: MenuDish[]
}

export interface Group {
  code: string
  state: 'open' | 'ordered' | 'closed'
  host: string
  members: {
    guest_id: string | null
    name: string
    dishes: { dish_id: string; name: string; restaurant_name: string; quantity: number }[]
    total: number
  }[]
  total: number
  orders: {
    order_id: string
    restaurant_name: string
    status: Status
    total: number
    eta_minutes: number
  }[]
}

export interface GroupMenu {
  restaurants: { restaurant_id: string; name: string; cuisine: string; dishes: Dish[] }[]
  hidden: number
  nothing_matched: boolean
}

export interface Plan {
  dishes: { dish_id: string; guests: string }[]
}

export interface ToolCall {
  id: string
  name: string
  state: 'running' | 'done' | 'refused'
  note?: string
}

export interface Message {
  id: string
  role: 'user' | 'genie'
  text: string
  tools: ToolCall[]
  preview?: Preview
  plan?: Plan
  orderIds?: string[]
  failed?: boolean
}

export type ChatEvent =
  | { type: 'text'; text: string }
  | { type: 'text_replace'; replaces: string; text: string }
  | { type: 'tool_start'; id: string; name: string; args: Record<string, unknown> }
  | { type: 'tool_end'; id: string; name: string; error?: string; result?: any }
  | { type: 'cart'; data: Cart }
  | { type: 'preview'; data: Preview }
  | { type: 'order'; data: Order }
  | { type: 'done' }
  | { type: 'error'; message: string }
