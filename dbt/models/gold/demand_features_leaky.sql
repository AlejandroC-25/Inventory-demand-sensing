-- NO USAR PARA PRONOSTICAR. Copia de demand_features con fuga a propósito.
-- Las ventanas terminan en "current row": incluyen la semana objetivo.

select
    sku,
    week_start - 1 as as_of_date,
    week_start as target_week,
    open_days,
    month(week_start) as target_month,
    lag(demand) over history as last_week,
    avg(demand) over last_4 as mean_4w,
    avg(demand) over last_8 as mean_8w,
    median(demand) over last_8 as median_8w,
    stddev(demand) over last_8 as std_8w,
    demand as target_demand
from {{ ref('weekly_demand') }}
window
    history as (partition by sku order by week_start),
    last_4 as (
        partition by sku order by week_start
        rows between 3 preceding and current row
    ),
    last_8 as (
        partition by sku order by week_start
        rows between 7 preceding and current row
    )
qualify row_number() over history > 8