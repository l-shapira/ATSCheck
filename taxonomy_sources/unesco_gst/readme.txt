====================================================
GENERAL NOTES
====================================================

Link to the dashboard: https://connect.unevoc.unesco.org/home/Global+Skills+Tracker/lang=en/menu=Country+analysis#top2
Terminology

OJA (Online Job Advertisement): A distinct online job advertisement.
Current Year: The reporting period currently displayed in the Global Skills Tracker dashboard.
Previous Year: The reporting period immediately preceding the Current Year period in the Global Skills Tracker dashboard.


Note on Year-over-Year Changes
Year-over-year changes in Online Job Advertisement (OJA) volumes should be interpreted with caution. Significant increases or decreases do not necessarily reflect underlying labour market trends. In some cases, these variations may result from:

- methodological improvements;
- changes in data sources or source coverage;
- updates to occupation or skill taxonomies;
- other maintenance activities affecting the underlying data.

For additional information on known data changes, source updates and methodological notes, please refer to the Lightcast Knowledge Base:

https://kb.lightcast.io/en/

====================================================
DATASET NAME
====================================================

File name:
country_analysis.csv

Description:
This dataset provides an aggregated view of online job advertisements (OJAs) by country, occupation, economic activity and education level. It is intended to replicate the "Country Analysis" section of the Global Skills Tracker and can be used to compare labour demand across countries and occupational categories.

File format:
CSV (semicolon-separated)

Schema:

| Column | Data Type | Description |
|--------|-----------|-------------|
| country | String | Country where the online job advertisement was identified. |
| occupation_group | String | ISCO-08 occupation group (Level 1). |
| occupation_subgroup | String | ISCO-08 occupation subgroup (Level 2). |
| occupation | String | ISCO-08 occupation (Level 3). |
| macro_economic_activity | String | High-level ISIC macro-economic activity classification. |
| aggregate_economic_activity | String | Intermediate aggregated ISIC classification. |
| economic_activity | String | Detailed ISIC economic activity section. |
| aggregate_education | String | Aggregated education level. |
| education | String | Education level associated with the posting. |
| oja_current_year | Integer | Number of distinct online job advertisements during the Current Year period. |
| oja_previous_year | Integer | Number of distinct online job advertisements during the Previous Year period. |


====================================================
DATASET NAME
====================================================

File name:
region_analysis.csv

Description:
This dataset provides aggregated online job advertisement counts by country, region, occupation and economic activity. It supports regional labour market analysis similar to the regional views available in the Global Skills Tracker.

File format:
CSV (semicolon-separated)

Schema:

| Column | Data Type | Description |
|--------|-----------|-------------|
| country | String | Country name. |
| region | String | Region within the selected country. |
| occupation_group | String | ISCO-08 occupation group (Level 1). |
| occupation_subgroup | String | ISCO-08 occupation subgroup (Level 2). |
| occupation | String | ISCO-08 occupation (Level 3). |
| macro_economic_activity | String | High-level ISIC macro-economic activity. |
| aggregate_economic_activity | String | Intermediate aggregated ISIC classification. |
| economic_activity | String | Detailed ISIC economic activity section. |
| oja_current_year | Integer | Distinct OJAs during the Current Year period. |
| oja_previous_year | Integer | Distinct OJAs during the Previous Year period. |

====================================================
DATASET NAME
====================================================

File name:
skills_insight.csv

Description:
This dataset contains aggregated skill demand by country, occupation and sector. Each skill is classified according to its type and is enriched with indicators identifying whether it belongs to the AI, Digital or Green skill taxonomies. The dataset supports analyses equivalent to the Skills Insights section of the Global Skills Tracker.

File format:
CSV (semicolon-separated)

Schema:

| Column | Data Type | Description |
|--------|-----------|-------------|
| country | String | Country name. |
| occupation_group | String | ISCO-08 occupation group (Level 1). |
| occupation | String | ISCO-08 occupation (Level 3). |
| macro_industry | String | High-level ISIC macro-economic activity. |
| isic_1 | String | ISIC economic activity section. |
| skill_type | String | Skill type (e.g. Common Skill, Specialized Skill). |
| skill_category | String | Skill category. |
| skill | String | Skill name. |
| oja_current_year | Integer | Distinct OJAs mentioning the skill during the Current Year period. |
| oja_previous_year | Integer | Distinct OJAs mentioning the skill during the Previous Year period. |
| ai_skill | Boolean | Indicates whether the skill belongs to the AI taxonomy. |
| digital_skill | Boolean | Indicates whether the skill belongs to the Digital taxonomy. |
| green_skill | Boolean | Indicates whether the skill belongs to the Green taxonomy. |

====================================================
DATASET NAME
====================================================

File name:
skills_occ_pervasiveness.csv

Description:
This dataset provides occupation-level indicators describing the prevalence of AI, Digital and Green skills within online job advertisements. It includes both advertisement counts and counts of required skills.

File format:
CSV (semicolon-separated)

Schema:

| Column | Data Type | Description |
|--------|-----------|-------------|
| country | String | Country name. |
| occupation_group | String | ISCO-08 occupation group (Level 1). |
| occupation | String | ISCO-08 occupation (Level 3). |
| period | String | Reporting period (Current Year or Previous Year). |
| oja | Integer | Number of distinct online job advertisements. |
| oja_green | Integer | Distinct OJAs containing at least one Green skill. |
| oja_digital | Integer | Distinct OJAs containing at least one Digital skill. |
| oja_ai | Integer | Distinct OJAs containing at least one AI skill. |
| number_of_skills_required | Integer | Number of distinct posting-skill combinations. |
| number_of_green_skills_required | Integer | Number of distinct Green posting-skill combinations. |
| number_of_digital_skills_required | Integer | Number of distinct Digital posting-skill combinations. |
| number_of_ai_skills_required | Integer | Number of distinct AI posting-skill combinations. |

====================================================
DATASET NAME
====================================================

File name:
skills_economic_activity_pervasiveness.csv

Description:
This dataset provides sector-level indicators describing the prevalence of AI, Digital and Green skills across economic activities. It mirrors the sector-oriented Skills Insights analyses of the Global Skills Tracker.

File format:
CSV (semicolon-separated)

Schema:

| Column | Data Type | Description |
|--------|-----------|-------------|
| country | String | Country name. |
| macro_economic_activity | String | High-level ISIC macro-economic activity. |
| economic_activity | String | ISIC economic activity section. |
| period | String | Reporting period (Current Year or Previous Year). |
| oja | Integer | Number of distinct online job advertisements. |
| oja_green | Integer | Distinct OJAs containing at least one Green skill. |
| oja_digital | Integer | Distinct OJAs containing at least one Digital skill. |
| oja_ai | Integer | Distinct OJAs containing at least one AI skill. |
| number_of_skills_required | Integer | Number of distinct posting-skill combinations. |
| number_of_green_skills_required | Integer | Number of distinct Green posting-skill combinations. |
| number_of_digital_skills_required | Integer | Number of distinct Digital posting-skill combinations. |
| number_of_ai_skills_required | Integer | Number of distinct AI posting-skill combinations. |
