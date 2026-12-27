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
  warnings: string[]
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
}

export interface Dish {
  dish_id: string
  name: string
  price: number
  spice_level: number
}

export interface Group {
  code: string
  state: 'open' | 'ordered' | 'closed'
  host: string
  restaurant_name: string
  members: {
    guest_id: string | null
    name: string
    dishes: { dish_id: string; name: string; quantity: number }[]
    total: number
  }[]
  total: number
  order_status: Status | null
  eta_minutes: number | null
}

export interface Plan {
  dishes: { dish_id: string; guests: string }[]
}

export interface ToolCall {
  id: string
  name: string
  args: Record<string, unknown>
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
  orderId?: string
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
