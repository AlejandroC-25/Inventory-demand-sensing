-- Recalcula el promedio usando solo semanas anteriores a la fecha de corte.
-- Falla si demand_features usó algo que todavía no se conocía.

with past_weeks as (

    select
        f.sku,
        f.target_week,
        f.mean_4w,
        w.demand
    from {{ ref('demand_features') }} as f
    inner join {{ ref('weekly_demand') }} as w
        on f.sku = w.sku and w.week_start <= f.as_of_date
    qualify row_number() over (
        partition by f.sku, f.target_week order by w.week_start desc
    ) <= 4

)

select sku, target_week
from past_weeks
group by sku, target_week, mean_4w
having abs(avg(demand) - mean_4w) > 0.001