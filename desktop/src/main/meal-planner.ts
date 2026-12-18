import catalog from "../renderer/public/meal-recipes.json";
import submitted from "../renderer/public/submitted-chinese-recipes.json";
import type { MealDay, MealPlanResult, MealPlannerInput, MealRecipe, MealSlot, PlannedMeal } from "../shared/contracts";

export const MEAL_SLOTS: MealSlot[] = ["breakfast", "lunch", "dinner"];
const shares = { breakfast: 0.28, lunch: 0.38, dinner: 0.34 };
const portions = [0.75, 1, 1.25, 1.5];
const recipesById = new Map<string, MealRecipe>((catalog as MealRecipe[]).map(recipe => [recipe.id, recipe]));
for (const recipe of submitted as MealRecipe[]) recipesById.set(recipe.id, recipe);
const recipes = [...recipesById.values()];

export function mealRecipes(): MealRecipe[] {
  return recipes;
}

function positive(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

export function eligibleMeals(slot: MealSlot, excluded: string[] | undefined, requireNutrition: boolean): MealRecipe[] {
  const restrictions = Array.isArray(excluded) ? excluded.filter(value => typeof value === "string" && value.trim()).map(value => value.trim().toLowerCase()) : [];
  return recipes.filter(recipe =>
    recipe.id.startsWith("chinese-") &&
    recipe.slots.includes(slot) &&
    (!requireNutrition || (positive(recipe.calories) !== null && recipe.protein !== null)) &&
    !restrictions.some(value => recipe.allergens.includes(value) || recipe.ingredients.toLowerCase().includes(value))
  );
}

export function planMeals(input: MealPlannerInput): MealPlanResult {
  const first = new Date(input?.startDate + "T12:00:00Z");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input?.startDate) || !Number.isFinite(first.getTime()) ||
      first.toISOString().slice(0, 10) !== input.startDate) throw new Error("请选择有效的计划日期");
  const calories = positive(input.calories);
  const protein = positive(input.protein);
  const generation = Number.isSafeInteger(input.generation) ? Number(input.generation) : 0;
  const pools = Object.fromEntries(MEAL_SLOTS.map(slot => [slot, eligibleMeals(slot, input.excluded, calories !== null || protein !== null)])) as Record<MealSlot, MealRecipe[]>;
  const previousDays = new Map((input.previousDays || []).slice(0, 7).map(day => [day.date, day.meals]));
  const previousWeek = new Set([...previousDays.values()].flatMap(meals => MEAL_SLOTS.map(slot => meals?.[slot]?.recipeId)));
  const recent = new Set((input.recentRecipeIds || []).slice(-63));
  const uses = new Map<string, number>();
  const days: MealDay[] = [];
  let limited = false;
  let changedMeals = 0;
  for (let dayIndex = 0; dayIndex < 7; dayIndex++) {
    const date = new Date(first);
    date.setUTCDate(date.getUTCDate() + dayIndex);
    const dayDate = date.toISOString().slice(0, 10);
    const oldDay = previousDays.get(dayDate);
    const meals: MealDay["meals"] = {};
    const usedToday = new Set<string>();
    for (const slot of MEAL_SLOTS) {
      const oldId = oldDay?.[slot]?.recipeId;
      const available = pools[slot].filter(recipe => !usedToday.has(recipe.id));
      const alternatives = oldId ? available.filter(recipe => recipe.id !== oldId) : available;
      const distinct = alternatives.length ? alternatives : available;
      const unusedThisWeek = distinct.filter(recipe => !uses.has(recipe.id));
      const unusedLastWeek = unusedThisWeek.filter(recipe => !previousWeek.has(recipe.id));
      const candidates = unusedLastWeek.length ? unusedLastWeek : unusedThisWeek.length ? unusedThisWeek : distinct;
      const target = calories === null ? null : calories * shares[slot];
      const proteinTarget = protein === null ? null : protein * shares[slot];
      let best: PlannedMeal | undefined;
      let minScore = Infinity;
      const rotation = candidates.length ? ((generation * 19 + dayIndex * 7) % candidates.length + candidates.length) % candidates.length : 0;
      for (let offset = 0; offset < candidates.length; offset++) {
        const recipe = candidates[(offset + rotation) % candidates.length];
        for (const serving of target !== null || proteinTarget !== null ? portions : [1]) {
          const energyLoss = target === null ? 0 : Math.abs(recipe.calories! * serving - target) / target;
          const proteinLoss = proteinTarget === null ? 0 : Math.abs(recipe.protein! * serving - proteinTarget) / proteinTarget;
          const stylePenalty = recipe.tags.includes(input.style) ? 0 : 0.16;
          const score = energyLoss + proteinLoss * 0.22 + stylePenalty + (uses.get(recipe.id) || 0) * 1.25 +
            Math.abs(serving - 1) * 0.25 + Number(recent.has(recipe.id)) * 0.13 + offset * 0.003;
          if (score < minScore) {
            best = { recipeId: recipe.id, portions: serving };
            minScore = score;
          }
        }
      }
      if (!best) {
        limited = true;
        continue;
      }
      meals[slot] = best;
      if (oldDay && best.recipeId !== oldId) changedMeals += 1;
      if (oldId && oldId === best.recipeId) limited = true;
      usedToday.add(best.recipeId);
      uses.set(best.recipeId, (uses.get(best.recipeId) || 0) + 1);
      const selected = candidates.find(recipe => recipe.id === best.recipeId);
      if (target && selected?.calories && Math.abs(selected.calories * best.portions - target) > 0.3 * target) limited = true;
    }
    days.push({ date: dayDate, meals });
  }
  return { days, limited, changedMeals: previousDays.size ? changedMeals : undefined };
}
