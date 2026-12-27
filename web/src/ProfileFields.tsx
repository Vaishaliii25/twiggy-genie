import type { Profile } from './types'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS = { veg: 'Vegetarian', jain: 'Jain', eggetarian: 'Eggetarian', nonveg: 'Non-veg' }
const ALLERGENS = {
  dairy: 'Dairy',
  gluten: 'Gluten',
  soy: 'Soy',
  peanut: 'Peanut',
  tree_nut: 'Tree nuts',
  egg: 'Egg',
  shellfish: 'Shellfish',
}

const chosen = (userId: string) => `twiggy-preferences-${userId}`

/** Someone who came in without an account and hasn't said what they eat. */
export const noPreferences = (p: Profile) =>
  !p.email && p.diet === 'nonveg' && !p.allergens.length && !p.budget && !localStorage.getItem(chosen(p.user_id))

export const keepPreferences = (p: Profile) => localStorage.setItem(chosen(p.user_id), 'yes')

const cityCentre = (city: unknown) => `City centre, ${city}`

export function ProfileFields({ profile }: { profile?: Profile }) {
  return (
    <>
      <div className="row">
        <label>
          Name
          <input name="name" maxLength={80} defaultValue={profile?.name} autoComplete="name" />
        </label>
        <label>
          City
          <select name="city" defaultValue={profile?.city}>
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Delivery address
        <input
          name="address"
          maxLength={200}
          defaultValue={profile?.address === cityCentre(profile?.city) ? '' : profile?.address}
          placeholder="City centre"
          autoComplete="street-address"
        />
      </label>
      <FoodFields profile={profile} />
      <label>
        Usual budget per order (₹)
        <input
          name="budget"
          type="number"
          min={1}
          inputMode="numeric"
          defaultValue={profile?.budget ?? ''}
          placeholder="Optional"
        />
        <small>You’ll be asked twice before going over it.</small>
      </label>
    </>
  )
}

/** Diet and allergies. */
export function FoodFields({ profile }: { profile?: Profile }) {
  return (
    <>
      <fieldset>
        <legend>Diet</legend>
        <div className="chips">
          {Object.entries(DIETS).map(([value, label]) => (
            <label key={value} className="chip">
              <input
                type="radio"
                name="diet"
                value={value}
                required
                defaultChecked={profile && !noPreferences(profile) && value === profile.diet}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Allergies</legend>
        <div className="chips">
          {Object.entries(ALLERGENS).map(([value, label]) => (
            <label key={value} className="chip">
              <input
                type="checkbox"
                name="allergens"
                value={value}
                defaultChecked={profile?.allergens.includes(value)}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
    </>
  )
}

export function readProfile(form: FormData, profile?: Profile) {
  // Allergens typed in chat or through the API may not have a checkbox here. Keep them.
  const other = profile?.allergens.filter((a) => !(a in ALLERGENS)) ?? []
  const budget = String(form.get('budget'))
  return {
    name: form.get('name'),
    city: form.get('city'),
    address: form.get('address') || cityCentre(form.get('city')),
    diet: form.get('diet'),
    allergens: [...form.getAll('allergens'), ...other],
    budget: budget ? Number(budget) : null,
  }
}
